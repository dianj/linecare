"""Voice channel: an account number heard by speech-to-text is read back and confirmed before it is checked.

Found in T18.C1: Whisper got spoken account numbers right 4 times out of 10, so a misheard number would be checked
(and count as a failed attempt) without the caller ever hearing what the system understood.
"""
from linecare.session import VERIFIED
from linecare.tools.identity import verify_customer
from mocks.scenarios import DEMO_BY_ACCOUNT

DANIEL = DEMO_BY_ACCOUNT["QN-100001"]
OLIVER = DEMO_BY_ACCOUNT["QN-100004"]


def voice_session(new_session):
    session = new_session()
    session.channel = "voice"
    session.begin_turn()
    return session


def test_a_heard_account_number_is_read_back_before_any_check(new_session):
    session = voice_session(new_session)
    result = verify_customer(session, "QN-100001", pin=DANIEL.pin)
    assert result["status"] == "blocked" and result["reason"] == "read_back_account"
    assert "Q N, 1 0 0, 0 0 1" in result["message"]       # the words to say, digit by digit
    assert session.state != VERIFIED and session.failed_attempts == 0
    assert DANIEL.pin in session.secrets                   # kept for the next call, redacted from the history


def test_the_same_number_in_the_same_turn_is_still_not_checked(new_session):
    session = voice_session(new_session)
    verify_customer(session, "QN-100001", pin=DANIEL.pin)
    assert verify_customer(session, "QN-100001", pin=DANIEL.pin)["reason"] == "read_back_account"


def test_after_the_caller_confirms_the_kept_pin_is_used(new_session):
    session = voice_session(new_session)
    verify_customer(session, "QN-100001", pin=DANIEL.pin)
    session.begin_turn()                                   # "yes, that's right"
    result = verify_customer(session, "QN-100001")         # no PIN again: the caller already said it
    assert result["verified"] is True and session.account_no == "QN-100001"


def test_a_corrected_number_is_read_back_again(new_session):
    session = voice_session(new_session)
    verify_customer(session, "QN-100007", pin=OLIVER.pin)  # misheard
    session.begin_turn()                                   # "no, it is one zero zero zero zero four"
    again = verify_customer(session, "QN-100004")
    assert again["reason"] == "read_back_account" and "Q N, 1 0 0, 0 0 4" in again["message"]
    session.begin_turn()                                   # "yes"
    assert verify_customer(session, "QN-100004")["verified"] is True


def test_a_wrong_pin_after_read_back_counts_as_one_failure(new_session):
    session = voice_session(new_session)
    verify_customer(session, "QN-100001", pin="0000")
    session.begin_turn()
    result = verify_customer(session, "QN-100001")
    assert result["verified"] is False and result["attempts_left"] == 2


def test_without_a_kept_pin_the_check_still_needs_one(new_session):
    session = voice_session(new_session)
    verify_customer(session, "QN-100001")                  # the caller gave the number first, PIN not yet
    session.begin_turn()
    assert verify_customer(session, "QN-100001")["status"] == "error"
    assert verify_customer(session, "QN-100001", pin=DANIEL.pin)["verified"] is True


def test_typed_chat_has_no_read_back(new_session):
    session = new_session()
    session.begin_turn()
    assert verify_customer(session, "QN-100001", pin=DANIEL.pin)["verified"] is True


def test_the_voice_prompt_allows_reading_the_number_back(new_session):
    session = voice_session(new_session)
    verify_customer(session, "QN-100001", pin=DANIEL.pin)
    block = session.state_block()
    assert "read back" in block and "QN-100001" in block


def test_the_redaction_marker_as_pin_uses_the_kept_pin(new_session):
    # Found by the evals: after the read-back Gemma re-sent the PIN it saw in its redacted history, "[REDACTED]".
    from linecare.redaction import REDACTED

    session = voice_session(new_session)
    verify_customer(session, "QN-100001", pin=DANIEL.pin)
    session.begin_turn()
    assert verify_customer(session, "QN-100001", pin=REDACTED)["verified"] is True


def test_a_new_pin_given_after_the_read_back_is_used(new_session):
    session = voice_session(new_session)
    verify_customer(session, "QN-100001", pin="0000")
    session.begin_turn()                                   # "yes; sorry, my PIN is ..."
    assert verify_customer(session, "QN-100001", pin=DANIEL.pin)["verified"] is True


def test_on_voice_only_the_reply_is_short_not_the_work(new_session):
    """T18.C5: told only "at most two short sentences", the voice agent gave device steps without search_help and
    offered a restart or a visit in words without the tool call (voice evals: Gemma failed 6 of 6 such runs; 5 of 6
    passed with this line)."""
    block = voice_session(new_session).state_block()
    assert "at most two short sentences" in block
    assert "not the work" in block and "search_help" in block and "reboot_router" in block
    assert "not the work" not in new_session().state_block()          # chat replies are not limited
