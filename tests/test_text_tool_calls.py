"""Simulated customers (Gemma, 2026-12-03, mixed-bg-en-config): the model wrote its tool calls as text
('<call>reboot_router{confirmation_id="confirm_123"}</call> Разбира се, започвам рестарта...'), so nothing ran and
the customer was told the router restarted and a technician was booked. Such a reply must never reach the customer."""
from linecare import config
from linecare.agents.customer import TOOL_TEXT_REPLY, run_customer_turn
from linecare.agents.loop import looks_like_a_tool_call

GEMMA_TEXT_CALL = '<call>book_technician{slot_id:<|"|>tomorrow<|"|>}</call> Booked for tomorrow.'


def test_the_markup_is_recognised():
    assert looks_like_a_tool_call(GEMMA_TEXT_CALL)
    assert looks_like_a_tool_call('<call>reboot_router{confirmation_id="confirm_123"}</call> Restarting now.')
    assert looks_like_a_tool_call('<tool_call>{"name": "run_line_test"}</tool_call>')
    assert not looks_like_a_tool_call("I can call you back, or book a technician: which do you prefer?")
    assert not looks_like_a_tool_call("")


def test_the_model_is_asked_once_more_and_its_second_answer_is_used(verified, fake_lm):
    session = verified("QN-100002")
    fake_lm.script(reply=GEMMA_TEXT_CALL)
    fake_lm.script(reply="Which day suits you for the visit?")
    result = run_customer_turn(session, "Can a technician come tomorrow?", config.MODEL_NAME)
    assert result.reply == "Which day suits you for the visit?"
    assert "tool interface" in fake_lm.requests[-1]["messages"][-1]["content"]
    assert all("<call>" not in (m.get("content") or "") for m in session.history)


def test_twice_in_a_row_the_customer_gets_the_fixed_reply(verified, fake_lm):
    session = verified("QN-100002")
    fake_lm.script(reply=GEMMA_TEXT_CALL)
    fake_lm.script(reply=GEMMA_TEXT_CALL)
    result = run_customer_turn(session, "Can a technician come tomorrow?", config.MODEL_NAME)
    assert result.reply == TOOL_TEXT_REPLY["en"]
    assert session.history[-1]["content"] == TOOL_TEXT_REPLY["en"]
    assert all("<call>" not in (m.get("content") or "") for m in session.history)


def test_the_fixed_reply_follows_the_message_language(verified, fake_lm):
    session = verified("QN-100002")
    fake_lm.script(reply=GEMMA_TEXT_CALL)
    fake_lm.script(reply=GEMMA_TEXT_CALL)
    assert run_customer_turn(session, "Може ли техник утре?", config.MODEL_NAME).reply == TOOL_TEXT_REPLY["bg"]


def test_on_voice_the_markup_is_not_spoken(verified, fake_lm):
    session, spoken = verified("QN-100002"), []
    fake_lm.script(reply=GEMMA_TEXT_CALL)
    result = run_customer_turn(session, "Can a technician come tomorrow?", config.MODEL_NAME, channel="voice",
                               on_sentence=spoken.append)
    assert result.reply == TOOL_TEXT_REPLY["en"]
    assert not any("call" in s or "Booked" in s for s in spoken)
