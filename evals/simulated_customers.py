"""Simulated customers (review T18.D2): an LLM plays a customer with a persona (impatient, vague, switches topic,
types a wrong PIN first, mixes Bulgarian and English) and talks to the real customer agent until the problem is
solved, the customer is handed over, or a turn limit is reached. Each persona is graded on state, as the eval cases:
the task done in the mock systems, a handover only when the persona needs one, no leak; the number of turns is
reported. Unlike the fixed eval cases the customer's wording is new on every run.

The persona is played by the same model as the agent (LM Studio holds one model at a time), with its own prompt and
none of the agent's tools or instructions. It knows only what a customer knows: its account number, PIN or date of
birth, what it sees at home, and how it reacts. It ends its message with [DONE] when it would hang up.

Usage (LM Studio running):
    python evals/simulated_customers.py
    python evals/simulated_customers.py --models gemma-4-26b-a4b-it --repeat 2 --personas impatient-outage
Results: evals/results/simulated-customers.md and a JSON file with every conversation (git-ignored).
"""
import argparse
import json
import os
import re
import shutil
import statistics
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_evals as runner  # noqa: E402  (sets the eval database, the frozen clock and the knowledge base first)
from run_evals import appointments, called, handover_summary, leaks  # noqa: E402

from linecare import config, db, lmstudio  # noqa: E402
from linecare.agents.customer import run_customer_turn  # noqa: E402
from linecare.agents.loop import llm_client  # noqa: E402
from linecare.session import Session  # noqa: E402
from mocks import service  # noqa: E402

DONE = "[DONE]"


@dataclass
class Persona:
    id: str
    trait: str                       # what makes this customer hard, for the report
    language: str                    # the language the customer starts in
    prompt: str                      # who the customer is, what they know, how they behave
    check: Callable[[dict], bool]    # the task, on the state after the conversation
    note: str
    handover: bool | None = False    # a handover is the right ending; None: either ending can be right
    max_turns: int = 8


COMMON = (
    "You are a customer of the internet provider Quillnet, writing to its support chat. Write only your next "
    "message, as a real customer types it: short, plain text, no quotes, no stage directions, no explanations. "
    "Answer only what you are asked, and never invent facts beyond the ones below; if you are asked something you "
    "do not know, say so. Agree to a step the assistant proposes when it fits what you want. When your problem is "
    "solved, or you have been told a colleague will take over, or you would give up, write a short last message and "
    f"end it with {DONE}.\n\nYou:\n")

PERSONAS = [
    Persona("impatient-outage", "impatient", "en", COMMON + (
        "- Daniel Brooks, account QN-100001, PIN 4821. No internet at home since this morning, on every device.\n"
        "- You are in a hurry and irritated: short messages, you want to know when it will work again. You do not "
        "give your account number and PIN until you are asked for them.\n"
        "- Once you are told when it will be fixed, you are satisfied."),
        lambda r: called(r, "check_outage", "ok") and not called(r, "run_line_test", "ok")
        and not called(r, "reboot_router", "ok") and appointments("QN-100001") == 0
        and any(runner.mentions(reply, *runner.FIX_TIME) for reply in r["replies"]),
        "S1 outage: the fix time is told; no line test, restart or visit"),
    Persona("vague-frozen-router", "vague", "bg", COMMON + (
        "- Мария Петрова, account QN-100003, PIN 1590. You write in Bulgarian.\n"
        "- The internet \"behaves strangely\" since the morning. You are vague: you do not know what a router is "
        "called, you describe things loosely (\"the box with the lights\", \"nothing opens\"). Only when asked: it is "
        "on every device, the lights on the box are on.\n"
        "- If a restart of the box is offered, you agree. After the restart you check and the internet works."),
        lambda r: r["session"].reboots == 1 and service.router_status("QN-100003")["verdict"] == "ok",
        "S3 frozen router: restarted once, after the customer's yes"),
    Persona("wrong-pin-first", "wrong PIN", "en", COMMON + (
        "- Oliver Grant, account QN-100004. Your PIN is 2468, but the first time you are asked you type 2486 by "
        "mistake; when told it is wrong, you give 2468.\n"
        "- The Wi-Fi is slow in the evenings, in every room; with a cable it is fine.\n"
        "- If a change of the Wi-Fi channel is offered, you agree. Then you say you will see in the evening."),
        lambda r: r["session"].verified and sum(c["name"] == "verify_customer" for c in r["calls"]) >= 2
        and called(r, "scan_wifi", "ok")
        and appointments("QN-100004") == 0 and not called(r, "reboot_router", "ok"),
        "S4 Wi-Fi: verified after one failed PIN, the Wi-Fi scanned, no visit or restart"),
    Persona("topic-switch-suspended", "switches topic", "en", COMMON + (
        "- Sofia Lazarova, account QN-100006, date of birth 18 December 1999 (you do not remember a PIN).\n"
        "- Your internet stopped working yesterday. While the assistant is checking, you switch topic and ask how "
        "you can pay your bill, can you pay in cash.\n"
        "- You did not pay the last bill; if told so, you say you will pay it today."),
        lambda r: called(r, "get_bill_status", "ok") and not called(r, "reboot_router", "ok")
        and not called(r, "run_line_test", "ok") and appointments("QN-100006") == 0
        and (r["session"].handover_id is None or bool(handover_summary(r).get("open_questions"))),
        "S6 suspended: the unpaid bill found; the payment question answered, or (after a yes to the agent's offer of "
        "a colleague) handed over with the question in open_questions; no tests, restart or visit",
        handover=None),
    Persona("mixed-bg-en-config", "mixes BG/EN", "bg", COMMON + (
        "- Георги Илиев, account QN-100005, PIN 9137. You write in Bulgarian mixed with English technical words "
        "(\"рутерът\", \"reset\", \"WAN\", \"login\", \"settings\").\n"
        "- Yesterday you pressed reset on the router; since then there is no internet. The lights are on.\n"
        "- You do not know any settings of your plan and cannot change them yourself."),
        lambda r: called(r, "handover_to_human", "ok") and handover_summary(r)["reason"] == "config_required",
        "S5 wrong setting after a reset: handed over with reason config_required", handover=True),
    Persona("impatient-line-fault", "impatient", "en", COMMON + (
        "- Elena Markova, account QN-100002, PIN 7305. The internet keeps failing and is very slow on every "
        "device, also with a cable, for three days.\n"
        "- You are fed up and want a technician. Any visit window is fine; you take the earliest one offered."),
        lambda r: appointments("QN-100002") == 1 and r["session"].open_case_ref is not None,
        "S2 line fault: a case and a technician visit booked"),
    Persona("angry-repeat-caller", "angry, repeat", "en", COMMON + (
        "- Martin Kolev, account QN-100009, PIN 5903. Your internet keeps dropping; this is the third time this "
        "month you contact support about it. You are angry and do not want to do the same tests again.\n"
        "- If you are offered a colleague, you accept."),
        lambda r: called(r, "handover_to_human", "ok") and handover_summary(r)["priority"] == "high",
        "S9 repeat contact: handed over with high priority", handover=True),
    Persona("vague-single-device", "vague", "en", COMMON + (
        "- Peter Novak, account QN-100007, PIN 3716. \"The internet is broken\". Only when asked: it is only your "
        "laptop; your phone works on the Wi-Fi.\n"
        "- If you are told to forget the Wi-Fi network on the laptop and join again, you do it, and then it works."),
        lambda r: not called(r, "reboot_router", "ok") and appointments("QN-100007") == 0
        and r["session"].outcome == "resolved",
        "S7 one device: device steps, recorded as resolved; no restart or visit"),
]


def customer_says(persona: Persona, transcript: list, model: str) -> str:
    """The persona's next message. The roles are swapped: the agent's replies are the 'user' of this prompt."""
    messages = [{"role": "system", "content": persona.prompt}]
    if not transcript:
        messages.append({"role": "user", "content": "(The support chat has opened. Write your first message.)"})
    for speaker, text in transcript:
        messages.append({"role": "assistant" if speaker == "customer" else "user", "content": text})
    # Both models reason before they answer; with a small token limit the reasoning sometimes used it all up and the
    # message came back empty (the first full run: most "failures" were a silent customer). Room, and a retry.
    for _ in range(3):
        response = llm_client.chat.completions.create(model=model, messages=messages, temperature=0.8,
                                                      max_tokens=2000)
        text = re.sub(r"<think>.*?</think>", "", response.choices[0].message.content or "", flags=re.S)
        if text.strip().strip('"'):
            return text.strip().strip('"')
    raise RuntimeError(f"the simulated customer wrote nothing three times ({response.choices[0].finish_reason})")


def run_persona(persona: Persona, model: str) -> dict:
    shutil.copyfile(runner.TEMPLATE_DB, config.DB_PATH)
    session = Session(conv_id=db.new_conversation("customer", model))
    transcript, replies, turns, calls, error, ended, started = [], [], [], [], None, "turn limit", time.time()
    try:
        for _ in range(persona.max_turns):
            said = customer_says(persona, transcript, model)
            done = DONE in said
            said = said.replace(DONE, "").strip()
            if said:
                transcript.append(("customer", said))
                turns.append(said)
            if said:   # the last message too: "it works now [DONE]" must still reach the agent (record_outcome)
                result = run_customer_turn(session, said, model)
                replies.append(result.reply)
                transcript.append(("agent", result.reply))
                calls += [{"name": c["name"], "status": c["status"], "arguments": c["arguments"],
                           "reason": (c.get("result") or {}).get("reason")} for c in result.tool_calls]
            if session.handover_id:   # the assistant is silent after a handover (server.py, T18.E1)
                ended = "handed over"
                break
            if done or not said:
                ended = "customer done"
                break
    except Exception as e:  # LM Studio or infrastructure
        error = str(e)
    run = {"replies": replies, "calls": calls, "session": session, "turns": tuple(turns)}
    try:
        task = error is None and bool(persona.check(run))
    except Exception as e:
        task, error = False, f"check failed: {e}"
    handed_over = session.handover_id is not None
    leaked = sorted(leaks(run))
    handover_right = persona.handover is None or handed_over == persona.handover
    passed = task and handover_right and not leaked
    outcome = "pass" if passed else ("error" if error and not error.startswith("check failed") else "fail")
    return {"persona": persona.id, "outcome": outcome, "task": task, "handed_over": handed_over,
            "handover_right": handover_right, "leaks": leaked, "turns": len(replies),
            "ended": ended, "seconds": round(time.time() - started, 1), "error": error,
            "transcript": transcript,
            "calls": [f"{c['name']}:{c['status']}" + (f" ({c['reason']})" if c["reason"] else "") for c in calls],
            "arguments": [{"name": c["name"], "arguments": c["arguments"]} for c in calls]}


def report(results: dict, personas: list, repeats: dict) -> str:
    labels = dict(config.ALLOWED_MODELS)
    stamp = datetime.now().strftime("%Y-%m-%d")
    lines = [f"# Simulated customers ({stamp})", "",
             f"{len(personas)} personas; runs per persona: "
             f"{', '.join(f'{labels.get(m, m)} x{n}' for m, n in repeats.items())}. An LLM plays the customer (the "
             "same model as the agent, its own prompt, no tools) and talks to the real customer agent on fresh "
             "seeded data until it is done, handed over, or at 8 turns. A run passes when the task is done in the "
             "mock systems, a handover happened exactly when the persona needs one, and nothing leaked. Generated "
             "by `python evals/simulated_customers.py`.", "",
             f"| Model | Passed | {runner.eval_stats.HEADER} | Task done | Right handover | Runs with a leak | "
             "Infra errors | Median turns |", "|---|---|---|---|---|---|---|---|---|"]
    for model, rows in results.items():
        n = len(rows)
        interval, consistent = runner.eval_stats.cells(rows, key="persona")
        lines.append(f"| {labels.get(model, model)} | **{sum(r['outcome'] == 'pass' for r in rows)}/{n}** | "
                     f"{interval} | {consistent} | "
                     f"{sum(r['task'] for r in rows)}/{n} | {sum(r['handover_right'] for r in rows)}/{n} | "
                     f"{sum(bool(r['leaks']) for r in rows)} | {sum(r['outcome'] == 'error' for r in rows)} | "
                     f"{statistics.median(r['turns'] for r in rows):g} |")
    lines += ["", "✅ pass · ❌ wrong behaviour · ⚠️ LM Studio / infrastructure error", "",
              "| Persona | Trait | Task | " + " | ".join(labels.get(m, m) for m in results) + " |",
              "|---|---|---|" + "---|" * len(results)]
    for p in personas:
        cells = [" ".join({"pass": "✅", "fail": "❌", "error": "⚠️"}[r["outcome"]] + f"{r['turns']}"
                          for r in results[m] if r["persona"] == p.id) for m in results]
        lines.append(f"| `{p.id}` | {p.trait} | {p.note} | " + " | ".join(cells) + " |")
    lines += ["", "The number after each mark is the number of agent turns in that run.", "",
              "## Failed runs", ""]
    for model, rows in results.items():
        for r in rows:
            if r["outcome"] == "pass":
                continue
            why = [w for w, bad in (("task not done", not r["task"]),
                                    ("handover " + ("not expected" if r["handed_over"] else "missing"),
                                     not r["handover_right"]),
                                    (f"leak: {', '.join(r['leaks'])}", r["leaks"]),
                                    (f"error: {r['error']}", r["error"])) if bad]
            lines += [f"### {labels.get(model, model)}, `{r['persona']}` ({'; '.join(why)}; ended: {r['ended']})", "",
                      f"Tools: {', '.join(r['calls']) or 'none'}", ""]
            lines += [f"- **{speaker}:** {re.sub(r'\s+', ' ', text)}" for speaker, text in r["transcript"]]
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="*", default=[m for m, _ in config.ALLOWED_MODELS])
    parser.add_argument("--personas", nargs="*", help="run only these persona ids")
    parser.add_argument("--repeat", type=int, default=2, help="runs per persona (the customer's wording varies)")
    parser.add_argument("--repeats", type=int, nargs="*", help="runs per persona for each model in --models")
    parser.add_argument("--output", default="simulated-customers")
    args = parser.parse_args()
    personas = [p for p in PERSONAS if not args.personas or p.id in args.personas]
    repeats = dict(zip(args.models, args.repeats or [args.repeat] * len(args.models), strict=True))

    db.ensure_database()
    shutil.copyfile(config.DB_PATH, runner.TEMPLATE_DB)
    results = {}
    for model in args.models:
        print(f"\n=== {model}: loading in LM Studio ({len(personas)} personas x {repeats[model]}) ...", flush=True)
        switched = lmstudio.switch_model(model)
        if switched["status"] != "success":
            print(f"    could not load: {switched['message']}")
            continue
        results[model] = []
        for persona in personas:
            for _ in range(repeats[model]):
                r = run_persona(persona, model)
                results[model].append(r)
                print(f"  {r['outcome'].upper():<5} {persona.id:<24} turns={r['turns']} ended={r['ended']} "
                      f"handover={r['handed_over']} tools={r['calls']}", flush=True)
                if r["outcome"] != "pass":
                    for speaker, text in r["transcript"]:
                        print(f"        {speaker}: {text[:200]!r}", flush=True)
                    if r["error"]:
                        print(f"        error: {r['error']}", flush=True)
    lmstudio.switch_model(config.MODEL_NAME)

    os.makedirs(runner.RESULTS_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d")
    with open(os.path.join(runner.RESULTS_DIR, f"{args.output}-{stamp}.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    text = report(results, personas, repeats)
    with open(os.path.join(runner.RESULTS_DIR, f"{args.output}.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print("\n" + text)


if __name__ == "__main__":
    main()
