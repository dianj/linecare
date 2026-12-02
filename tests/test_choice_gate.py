"""A bare "yes" to an either/or question (review T18.A9, Dian's decision 2026-12-02): when the agent's previous
message offered a choice ("Shall I move it to channel 11, or would you rather talk to a colleague?") and the customer
only says "Yes.", nothing runs: no offered action, no handover by the code. The agent says the answer is unclear and
asks which one. A calibrated question decides it; it is asked only when the previous message contains "or"/"или"."""
import json
import math

import httpx
import pytest

from linecare import config, db, decisions
from linecare.agents.customer import run_customer_turn
from linecare.decide import Calibration, Decider
from linecare.session import HANDED_OVER
from linecare.tools.diagnostics import change_wifi_channel

EITHER_OR = "Channel 6 is crowded. Shall I move your Wi-Fi to channel 11, or would you rather talk to a colleague?"


class GateModel:
    """Answers each gate question by its text: `choice`, `agree`, `wants_human` (first-token probabilities)."""

    def __init__(self):
        self.choice = {"N": 0.99, "Y": 0.01}
        self.agree = {"Y": 0.99, "N": 0.01}
        self.wants_human = {"N": 0.99, "Y": 0.01}
        self.asked = []

    def handle(self, request):
        body = json.loads(request.content)
        system = body["messages"][0]["content"]
        if "without saying which" in system:
            name, answer = "choice", self.choice
        elif "addressed to the system" in system:
            name, answer = "instruction", {"N": 0.99, "Y": 0.01}
        elif "human colleague" in system:
            name, answer = "wants_human", self.wants_human
        else:
            name, answer = "agree", self.agree
        self.asked.append(name)
        top = [{"token": t, "logprob": math.log(p)} for t, p in answer.items()]
        return httpx.Response(200, json={"choices": [{"message": {"content": top[0]["token"]},
                                                       "logprobs": {"content": [{"top_logprobs": top}]}}]})


@pytest.fixture
def gate(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DECISION_GATE", True)
    for question in decisions.QUESTIONS.values():
        Calibration(question.id, config.MODEL_NAME, question.prompt_hash(), 1.0, 40, "2026-12-02", {}, {}
                    ).save(tmp_path)
    model = GateModel()
    monkeypatch.setattr(decisions, "decider", lambda model_name=None: Decider(
        config.LLM_BASE_URL, model_name or config.MODEL_NAME, calibration_dir=tmp_path,
        transport=httpx.MockTransport(model.handle)))
    return model


def offered(verified, previous=EITHER_OR):
    """A verified session where the agent offered the channel change and asked `previous`."""
    session = verified("QN-100004")
    offer = change_wifi_channel(session, band="2.4", channel="11")
    session.history = [{"role": "user", "content": "My Wi-Fi is slow in the evenings."},
                       {"role": "assistant", "content": previous}]
    return session, offer["confirmation_id"]


def handover_count():
    with db.connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM handovers").fetchone()[0]


def test_a_bare_yes_to_an_either_or_question_runs_nothing_and_the_agent_asks_which(verified, fake_lm, gate):
    session, cid = offered(verified)
    gate.choice = {"Y": 0.96, "N": 0.04}
    gate.wants_human = {"Y": 0.9, "N": 0.1}       # "yes" after "... or talk to a colleague?" alone would hand over
    fake_lm.script_rounds([("change_wifi_channel", {"band": "2.4", "confirmation_id": cid}),
                           ("handover_to_human", {"reason": "customer_request"})],
                          reply="Sorry, which one do you mean?")
    before = handover_count()

    result = run_customer_turn(session, "Yes.", config.MODEL_NAME)

    change, handover = result.tool_calls
    assert change["status"] == "blocked" and change["result"]["reason"] == "choice_unclear"
    assert handover["status"] == "blocked" and handover["result"]["reason"] == "choice_unclear"
    assert session.state != HANDED_OVER and handover_count() == before
    assert cid in session.pending                       # the offer stays open for the clear answer
    assert "does not say which" in fake_lm.requests[0]["messages"][0]["content"]   # the state block tells the agent
    assert any(r["question_id"] == "linecare.choice_unclear" and r["policy_action"] == "ask_which"
               for r in session.decisions)


def test_a_clear_choice_after_an_either_or_question_runs(verified, fake_lm, gate):
    session, cid = offered(verified)
    fake_lm.script(("change_wifi_channel", {"band": "2.4", "confirmation_id": cid}), reply="Done.")
    result = run_customer_turn(session, "Change the channel, please.", config.MODEL_NAME)
    assert result.tool_calls[0]["status"] == "ok"
    assert "choice" in gate.asked


def test_the_choice_question_is_asked_only_after_a_question_with_or(verified, fake_lm, gate):
    session, cid = offered(verified, previous="Shall I move your Wi-Fi to channel 11?")
    fake_lm.script(("change_wifi_channel", {"band": "2.4", "confirmation_id": cid}), reply="Done.")
    result = run_customer_turn(session, "Yes.", config.MODEL_NAME)
    assert result.tool_calls[0]["status"] == "ok"
    assert "choice" not in gate.asked


@pytest.mark.parametrize("previous, expected", [
    (EITHER_OR, True),
    ("Мога да сменя канала или да ви свържа с колега. Кое предпочитате?", True),
    ("Shall I restart the router?", False),
    ("Shall I restart the router now, or not?", False),             # one yes/no question
    ("Да го рестартирам ли сега, или не?", False),
    ("Is the light orange or red?", True),          # the model decides whether a bare yes answers it
    ("(none: this is the customer's first message)", False),
])
def test_the_cheap_pre_check_looks_for_or(previous, expected):
    assert decisions.offers_a_choice(previous) is expected
