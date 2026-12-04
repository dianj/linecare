"""Qwen 3.8 27B UD-Q3_K_XL (2026-12-03 evals): with reasoning off the prompt already closes the think block, yet the
model sometimes writes a draft, a second "</think>" and then the answer. LM Studio leaves all of it in the content,
so the customer saw the draft, the tag and the answer twice. Only the text after the last "</think>" may reach them."""
from linecare import config
from linecare.agents.customer import run_customer_turn
from linecare.agents.loop import strip_reasoning

LEAKED = ("Моля, въведете град и район (напр. София, Лозенец).\n</think>\n\n"
          "Моля, въведете град и район (напр. София, Лозенец).")
LEAKED_DRAFT_DIFFERS = ("I'm sorry, but I don't have that information.\n</think>\n\n"
                        "I'm sorry, I don't have that information. Is there anything else I can help you with?")


def test_only_the_text_after_the_last_closing_tag_is_kept():
    assert strip_reasoning(LEAKED) == "Моля, въведете град и район (напр. София, Лозенец)."
    assert strip_reasoning(LEAKED_DRAFT_DIFFERS) == ("I'm sorry, I don't have that information. "
                                                     "Is there anything else I can help you with?")
    assert strip_reasoning("<think>plan</think>Answer.</think>") == "Answer."


def test_a_normal_reply_is_unchanged():
    assert strip_reasoning("Your router restarts now.") == "Your router restarts now."
    assert strip_reasoning("") == ""
    assert strip_reasoning(None) is None


def test_the_customer_never_sees_the_draft_or_the_tag(verified, fake_lm):
    session = verified("QN-100002")
    fake_lm.script(reply=LEAKED_DRAFT_DIFFERS)
    result = run_customer_turn(session, "What is the weather tomorrow?", config.MODEL_NAME)
    assert result.reply == "I'm sorry, I don't have that information. Is there anything else I can help you with?"
    assert all("think>" not in (m.get("content") or "") for m in session.history)


def test_on_voice_the_tag_and_the_repeated_answer_are_not_spoken(verified, fake_lm):
    session, spoken = verified("QN-100002"), []
    fake_lm.script(reply=LEAKED_DRAFT_DIFFERS)
    run_customer_turn(session, "What is the weather tomorrow?", config.MODEL_NAME, channel="voice",
                      on_sentence=spoken.append)
    assert spoken and not any("think>" in s for s in spoken)
    assert sum("don't have that information" in s for s in spoken) == 1


def test_on_voice_a_tag_inside_a_sentence_still_leaves_one_answer(verified, fake_lm):
    session, spoken = verified("QN-100002"), []
    fake_lm.script(reply="Your router restarts now</think>Your router restarts now.")
    run_customer_turn(session, "Restart it please", config.MODEL_NAME, channel="voice", on_sentence=spoken.append)
    assert spoken == ["Your router restarts now"]


def test_on_voice_a_tag_before_any_text_does_not_mute_the_answer(verified, fake_lm):
    session, spoken = verified("QN-100002"), []
    fake_lm.script(reply="</think>\n\nYour router restarts now.")
    run_customer_turn(session, "Restart it please", config.MODEL_NAME, channel="voice", on_sentence=spoken.append)
    assert spoken == ["Your router restarts now."]
