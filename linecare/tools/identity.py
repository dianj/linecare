"""verify_customer: the identity gate. Account tools stay blocked until it succeeds."""
import logging
from collections import Counter
from datetime import date

from linecare import db
from linecare.crm import get_crm
from linecare.policy.escalation import REPEAT_CASES, REPEAT_WINDOW_DAYS
from linecare.redaction import REDACTED
from linecare.session import LOCKED, VERIFIED
from linecare.tools.common import blocked, error, normalise_account_no, ok
from linecare.voice.speech_text import spoken_account
from mocks import service as systems

log = logging.getLogger("linecare.tools")


def repeat_categories(account_no: str) -> dict:
    """Case categories with REPEAT_CASES or more cases in the last REPEAT_WINDOW_DAYS days (escalation policy, S9)."""
    try:
        cases = get_crm().list_cases(account_no, REPEAT_WINDOW_DAYS)
    except Exception:
        log.warning("CRM history not available at verification")
        return {}
    return {category: n for category, n in Counter(c.category for c in cases).items() if n >= REPEAT_CASES}


def read_back(session, account: str, pin: str | None, dob: str | None) -> dict:
    """Voice only: speech-to-text often mishears digits (T18.C1: 4/10 spoken account numbers right), so the number is
    read back and the check waits for the caller's confirmation in a later turn. Nothing is checked and no attempt is
    counted. A PIN or date of birth said with it is kept (and redacted), so the caller does not repeat it."""
    held = session.read_back or {}
    if pin is None and dob is None:
        pin, dob = held.get("pin"), held.get("dob")
    session.read_back = {"account": account, "turn": session.turn, "pin": pin, "dob": dob}
    session.secrets.update(s for s in (pin, dob) if s)
    return blocked("read_back_account", f"Voice call: before checking, read the account number back as "
                   f"\"{spoken_account(account)}\" and ask whether it is right. Call verify_customer with it again "
                   "only after the customer confirms; if they correct it, use the corrected number. The PIN or date "
                   "of birth they said is kept: do not ask for it again and never repeat it.")


def verify_customer(session, account_no: str, pin: str = None, dob: str = None) -> dict:
    if session.state == LOCKED:
        return blocked("identity_locked", "Identity checks are locked after too many failed attempts. Offer to "
                       "connect the customer with a colleague.", suggest_handover=True)
    account = normalise_account_no(account_no)
    if account is None:
        return error("account_no must look like QN-123456. Ask the customer to read it from their bill.")
    if session.state == VERIFIED:
        if account == session.account_no:
            return ok(verified=True, first_name=session.first_name, note="Already verified.")
        return blocked("already_verified", "This conversation is verified for another account. To help with a "
                       "different account the customer must start a new conversation.")
    if session.said_accounts is not None and account not in session.said_accounts:
        # Found by the simulated customers (T18.D2): asked only for a PIN, Gemma checked it against the example
        # number of its instructions, which is another customer's account; two more misses would have locked that
        # customer out. Nothing is checked and no attempt is counted.
        return blocked("account_not_from_customer", "Nothing was checked: the customer has not given this account "
                       "number in this conversation (an example number is not theirs). Ask the customer for the "
                       "account number on their bill.")

    # The redaction marker is never a credential: the model copies it from its history (found by the evals).
    pin = str(pin).strip() if pin not in (None, "", REDACTED) else None
    dob = str(dob).strip() if dob not in (None, "", REDACTED) else None
    if session.channel == "voice":
        held = session.read_back
        if held and held["account"] == account and (held.get("confirmed") or held["turn"] < session.turn):
            # The caller heard the number read back and confirmed it in a later turn: check it now.
            held["confirmed"] = True
            if pin is None and dob is None:
                pin, dob = held["pin"], held["dob"]
        else:
            return read_back(session, account, pin, dob)
    if (pin is None) == (dob is None):
        return error("Give exactly one of pin (4 digits) or dob (YYYY-MM-DD).")
    if pin is not None and not (pin.isdigit() and len(pin) == 4):
        return error("pin must be exactly 4 digits.")
    if dob is not None:
        try:
            date.fromisoformat(dob)
        except ValueError:
            return error("dob must be a date in the form YYYY-MM-DD.")
    session.secrets.add(pin or dob)
    if db.account_locked_until(account):
        # Locked by failures in this or other conversations: no check at all, so a lock cannot be worked around
        # by starting a new conversation. Same message for every account number.
        return blocked("identity_locked", "Identity checks for this account number are locked for a while after "
                       "too many failed attempts. Do not ask for the PIN again. Offer to connect the customer with a "
                       "colleague.", suggest_handover=True)

    customer = systems.get_customer(account)
    if customer is not None and systems.verify(account, pin=pin, dob=dob):
        db.clear_account_failures(account)
        session.mark_verified(customer)
        session.repeat_categories = repeat_categories(account)
        result = ok(verified=True, first_name=customer["first_name"], account_status=customer["status"])
        if session.repeat_categories:
            # Found by the evals: with the history only in create_case, Gemma offered a colleague late or never.
            history = ", ".join(f"{n} cases about {c}" for c, n in session.repeat_categories.items())
            result["crm_history"] = f"{history} in the last {REPEAT_WINDOW_DAYS} days"
            result["next_step"] = ("If the customer's problem is the same one, this is a repeat contact: say you can "
                                   "see the earlier cases and offer a colleague now (handover_to_human with reason "
                                   "repeat_contact once they agree). You may run the remote checks first.")
        if customer["status"] == "suspended":
            # Found by the evals: Gemma asked "shall I check your bill?" instead of checking it.
            result["next_step"] = ("The account is suspended. Call get_bill_status now, in this turn, and explain "
                                   "the overdue balance; no technical tests are needed.")
        return result
    # The same answer for an unknown account and a wrong PIN, so the tool cannot be used to probe accounts.
    account_locked = db.record_account_failure(account)
    if session.record_failed_attempt() or account_locked:
        if session.state != LOCKED:
            session.lock()
        return blocked("identity_locked", "Verification failed too many times; identity checks are locked for "
                       "15 minutes. Do not ask for the PIN again. Offer to connect the customer with a colleague.",
                       suggest_handover=True)
    return ok(verified=False, attempts_left=session.attempts_left(),
              message="The details do not match. Ask the customer to check the account number and PIN (or date of "
                      "birth). Never repeat the PIN or date of birth back.")
