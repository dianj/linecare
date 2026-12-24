"""Record the model's answers once, replay them without LM Studio (review T18.D3, T25.S10; as in the concierge).

A small HTTP server stands in front of the model at `LLM_BASE_URL`. In **record** mode it forwards every
`/chat/completions` request to LM Studio and keeps each successful answer under a key: the SHA-256 of the request
body as canonical JSON (model, messages, schema, temperature, token limit, logprobs ...). The same request can come
more than once (two eval cases that open with the same message) and the model may answer it differently each time,
so every answer is kept, in order. In **replay** mode it answers from that tape only, the n-th time a request comes
with its n-th answer; a request it has not seen (or more often than recorded) gets HTTP 500 and is counted as a
miss. The decision gates (confirmation, wants-a-person, choice) use the same endpoint, so their answers are recorded
too. Two things in the requests change from run to run and are held fixed while taping: the clock (FROZEN_NOW, as in
every eval run) and the confirmation ids (`RepeatableIds`).

    python evals/run_evals.py --models gemma-4-26b-a4b-it --record evals/recordings/gemma.json
    python evals/run_evals.py --replay evals/recordings/gemma.json      # no LM Studio, no GPU (CI)

What a replay proves: with the model's answers held fixed, the agent loop, the tools, the identity check, the
confirmation gate, the leak checks and the case checks still produce the recorded outcomes. A miss means the
request changed (a prompt, a tool schema, a tool result): that is a behaviour change to look at, and the tape is
recorded again on purpose.
"""
import hashlib
import json
import threading
import urllib.error
import urllib.request
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def request_key(body: bytes) -> str:
    canonical = json.dumps(json.loads(body), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def request_summary(body: bytes) -> dict:
    payload = json.loads(body)
    schema = (payload.get("response_format") or {}).get("json_schema") or {}
    return {"name": schema.get("name") or ("gate" if payload.get("logprobs") else "chat"),
            "model": payload.get("model")}


class RepeatableIds:
    """Stands in for `secrets` in linecare.session while taping: confirmation ids (CF-...) reach the model, so a random
    one would change the request on every run. `reset()` at the start of each case."""

    def __init__(self):
        self.count = 0

    def reset(self):
        self.count = 0

    def token_hex(self, nbytes: int = 3) -> str:
        self.count += 1
        return f"{self.count:0{2 * nbytes}x}"


class ModelTape:
    def __init__(self, mode: str, path: Path, upstream: str | None = None):
        if mode not in ("record", "replay"):
            raise ValueError(f"mode must be record or replay, not {mode!r}")
        if mode == "record" and not upstream:
            raise ValueError("recording needs the upstream model URL")
        self.mode, self.path, self.upstream = mode, Path(path), (upstream or "").rstrip("/")
        self.responses: dict[str, list[dict]] = {}   # request key -> the answers, in the order they came
        self.served: dict[str, int] = {}             # replay: how many answers of each key were given
        self.meta: dict = {}
        self.misses: list[dict] = []
        self.lock = threading.Lock()
        self.server: ThreadingHTTPServer | None = None

    # --- lifecycle ---------------------------------------------------------------------------------------------

    def start(self) -> "ModelTape":
        if self.mode == "replay":
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.responses = data.pop("responses")
            self.meta = data
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        if self.mode == "record":
            self.save()

    def __enter__(self) -> "ModelTape":
        return self.start()

    def __exit__(self, *exc):
        self.stop()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"recorded": date.today().isoformat(), **self.meta,
                "responses": dict(sorted(self.responses.items()))}
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")

    # --- HTTP ----------------------------------------------------------------------------------------------------

    def _answer(self, path: str, body: bytes) -> tuple[int, dict]:
        key = request_key(body)
        if self.mode == "replay":
            with self.lock:
                answers, n = self.responses.get(key, []), self.served.get(key, 0)
                found = answers[n] if n < len(answers) else None
                if found is None:
                    self.misses.append(request_summary(body))
                else:
                    self.served[key] = n + 1
            return (200, found) if found is not None else (500, {"error": "not recorded: the request changed"})
        request = urllib.request.Request(f"{self.upstream}{path.removeprefix('/v1')}", data=body, method="POST",
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=600) as response:
                status, answer = response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, {"error": exc.read().decode("utf-8", "replace")[:500]}
        except (urllib.error.URLError, TimeoutError) as exc:
            return 502, {"error": f"model not reachable: {exc}"}
        if status == 200:
            with self.lock:
                self.responses.setdefault(key, []).append(answer)
        return status, answer

    def _handler(self):
        tape = self

        class Handler(BaseHTTPRequestHandler):
            def _send(self, code: int, body: dict):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):  # noqa: N802 (http.server API)
                if not self.path.endswith("/models"):
                    return self._send(404, {"error": "not found"})
                if tape.mode == "replay":
                    model = tape.meta.get("model")
                    return self._send(200, {"object": "list", "data": [{"id": model, "object": "model"}]
                                             if model else []})
                try:
                    with urllib.request.urlopen(f"{tape.upstream}/models", timeout=10) as response:
                        return self._send(response.status, json.loads(response.read()))
                except (urllib.error.URLError, TimeoutError):
                    return self._send(502, {"error": "model not reachable"})

            def do_POST(self):  # noqa: N802
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                self._send(*tape._answer(self.path, body))

            def log_message(self, *args):
                pass

        return Handler


def replay_verdict(tape: ModelTape, recorded: dict[str, str], runs: list[dict]) -> int:
    """0 when every request was on the tape and every recorded pass still passes; else 1, with the reasons."""
    now = {r["case"]: r["outcome"] for r in runs}
    regressions = sorted(c for c, outcome in recorded.items() if outcome == "pass" and now.get(c) != "pass")
    fixed = sorted(c for c, outcome in recorded.items() if outcome != "pass" and now.get(c) == "pass")
    print(f"Replay: {sum(o == 'pass' for o in now.values())}/{len(now)} passed; {len(tape.misses)} request(s) not on "
          f"the tape; recorded passes that now fail: {regressions or 'none'}; now passing: {fixed or 'none'}")
    for miss in tape.misses:
        print(f"  not recorded: {miss}")
    return 1 if tape.misses or regressions else 0
