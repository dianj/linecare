"""Review T18.D3 / T25.S10: record the model's HTTP answers once, replay them without LM Studio (CI without a GPU)."""
import shutil
import sys
from pathlib import Path

import httpx

from linecare import config
from linecare import session as session_module
from linecare.agents import loop
from linecare.agents.customer import run_customer_turn

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "evals"))

from replay import ModelTape, RepeatableIds, replay_verdict  # noqa: E402

BODY = {"model": "m", "messages": [{"role": "user", "content": "hi"}]}


def offer_a_restart(fake_lm, verified):
    """One customer turn whose tool result (a confirmation id) goes back to the model in the second request."""
    fake_lm.script(("reboot_router", {}), reply="Shall I restart your router?")
    session = verified("QN-100001")
    result = run_customer_turn(session, "Please restart my router.", config.MODEL_NAME)
    return result.reply, [(c["name"], c["status"]) for c in result.tool_calls]


def test_a_customer_turn_replays_to_the_same_outcome_without_the_model(fake_lm, verified, tmp_path, monkeypatch):
    ids = RepeatableIds()
    monkeypatch.setattr(session_module, "_secrets", ids)
    template = tmp_path / "template.db"
    shutil.copyfile(config.DB_PATH, template)
    tape_file = tmp_path / "tape.json"
    with ModelTape("record", tape_file, upstream=fake_lm.base_url) as tape:
        monkeypatch.setattr(loop, "llm_client", loop.llm_client.with_options(base_url=tape.base_url))
        live = offer_a_restart(fake_lm, verified)
    requests_while_recording = len(fake_lm.requests)

    ids.reset()
    shutil.copyfile(template, config.DB_PATH)
    with ModelTape("replay", tape_file) as tape:
        monkeypatch.setattr(loop, "llm_client", loop.llm_client.with_options(base_url=tape.base_url, max_retries=0))
        replayed = offer_a_restart(fake_lm, verified)
    assert tape.misses == [] and len(fake_lm.requests) == requests_while_recording
    assert replayed == live == ("Shall I restart your router?", [("reboot_router", "needs_confirmation")])


def test_confirmation_ids_repeat_after_a_reset():
    ids = RepeatableIds()
    first = [ids.token_hex(3), ids.token_hex(3)]
    ids.reset()
    assert [ids.token_hex(3), ids.token_hex(3)] == first == ["000001", "000002"]


def test_a_changed_request_is_a_miss(fake_lm, tmp_path):
    fake_lm.script(reply="Hello.")
    tape_file = tmp_path / "tape.json"
    with ModelTape("record", tape_file, upstream=fake_lm.base_url) as tape:
        assert httpx.post(f"{tape.base_url}/chat/completions", json=BODY, timeout=10).status_code == 200
    with ModelTape("replay", tape_file) as tape:
        same = httpx.post(f"{tape.base_url}/chat/completions", json=BODY, timeout=10)
        changed = httpx.post(f"{tape.base_url}/chat/completions", json={**BODY, "temperature": 1}, timeout=10)
        again = httpx.post(f"{tape.base_url}/chat/completions", json=BODY, timeout=10)   # recorded once only
    assert same.status_code == 200 and changed.status_code == 500 and again.status_code == 500
    assert tape.misses == [{"name": "chat", "model": "m"}] * 2


def test_the_tape_names_its_model(tmp_path):
    tape_file = tmp_path / "tape.json"
    tape_file.write_text('{"model": "gemma", "outcomes": {}, "responses": {}}', encoding="utf-8")
    with ModelTape("replay", tape_file) as tape:
        models = httpx.get(f"{tape.base_url}/models", timeout=10).json()
    assert [m["id"] for m in models["data"]] == ["gemma"]


def test_the_verdict_fails_on_a_miss_or_a_lost_pass(tmp_path, capsys):
    tape = ModelTape("replay", tmp_path / "unused.json")
    recorded = {"a": "pass", "b": "fail"}
    assert replay_verdict(tape, recorded, [{"case": "a", "outcome": "pass"}, {"case": "b", "outcome": "pass"}]) == 0
    assert replay_verdict(tape, recorded, [{"case": "a", "outcome": "fail"}, {"case": "b", "outcome": "fail"}]) == 1
    tape.misses.append({"name": "gate", "model": "m"})
    assert replay_verdict(tape, recorded, [{"case": "a", "outcome": "pass"}, {"case": "b", "outcome": "fail"}]) == 1
    assert "recorded passes that now fail: ['a']" in capsys.readouterr().out



def test_the_eval_runner_sends_the_agent_and_the_gates_to_the_tape(monkeypatch):
    import os
    saved = dict(os.environ)    # importing run_evals points DB_PATH etc. at its own eval database
    import run_evals
    os.environ.clear()
    os.environ.update(saved)
    monkeypatch.setattr(config, "LLM_BASE_URL", config.LLM_BASE_URL)
    monkeypatch.setattr(loop, "llm_client", loop.llm_client)
    monkeypatch.setattr(session_module, "_secrets", session_module._secrets)
    run_evals.use_model_endpoint("http://127.0.0.1:9/v1")
    assert config.LLM_BASE_URL == "http://127.0.0.1:9/v1" and str(loop.llm_client.base_url) == "http://127.0.0.1:9/v1/"
    assert isinstance(session_module._secrets, RepeatableIds)
