"""Live handover in the same chat (review T18.E1): after a handover the assistant is silent; the customer's messages
go to the operator who claimed it, and the operator's replies appear in the customer's chat (both sides poll).

Messages are stored redacted, per handover, in `live_messages`. A customer message waits while the handover is
queued; once it is closed the chat has ended. Only the operator who claimed a handover can write in it.
"""
import json

from linecare import db
from linecare.handover_queue import QueueError, get_row
from linecare.redaction import redact_text
from mocks import clock

MAX_CHARS = 2000
NOTICES = {
    "joined": {"en": "A colleague has joined the chat.", "bg": "Колега се включи в разговора."},
    "closed": {"en": "Your colleague has closed this conversation. Start a new conversation if you need more help.",
               "bg": "Колегата приключи разговора. Започнете нов разговор, ако имате нужда от още помощ."},
}


def _language(row) -> str:
    language = json.loads(row["summary_json"]).get("language")
    return language if language in ("en", "bg") else "en"


def _add(conn, handover_id: str, sender: str, text: str, staff_id: str = None) -> int:
    return conn.execute("INSERT INTO live_messages (handover_id, sender, text_redacted, staff_id, created_at) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (handover_id, sender, text, staff_id, clock.now().isoformat())).lastrowid


def notice(handover_id: str, kind: str) -> None:
    """A system line for both sides: the operator joined, or closed the chat (in the handover's language)."""
    row = get_row(handover_id)
    with db.connect() as conn:
        _add(conn, handover_id, "system", NOTICES[kind][_language(row)])


def from_customer(handover_id: str, text: str, secrets: set[str] = frozenset()) -> dict:
    """The customer's message for the operator, redacted like any stored customer text."""
    row = get_row(handover_id)
    if row["status"] == "closed":
        raise QueueError("closed", NOTICES["closed"][_language(row)])
    text = redact_text(text.strip()[:MAX_CHARS], secrets)
    with db.connect() as conn:
        message_id = _add(conn, handover_id, "customer", text)
    return {"id": message_id, "status": row["status"], "text": text}


def from_operator(handover_id: str, staff, text: str) -> dict:
    row = get_row(handover_id)
    if row["status"] != "claimed" or row["claimed_by"] != staff.staff_id:
        raise QueueError("not_yours", "Only the operator who claimed this handover can write in its chat.")
    text = redact_text(text.strip()[:MAX_CHARS])
    if not text:
        raise QueueError("empty", "Write a message.")
    with db.connect() as conn:
        message_id = _add(conn, handover_id, "operator", text, staff.staff_id)
    db.audit(staff.staff_id, staff.role, "live_message", row["account_no"], handover_id)
    return {"id": message_id, "status": row["status"]}


def messages(handover_id: str, after: int = 0) -> dict:
    """The chat after message `after`, and the handover's status (queued, claimed or closed)."""
    row = get_row(handover_id)
    with db.connect() as conn:
        rows = conn.execute("SELECT id, sender, text_redacted, created_at FROM live_messages WHERE handover_id = ? "
                            "AND id > ? ORDER BY id", (handover_id, after)).fetchall()
    return {"status": row["status"],
            "messages": [{"id": r["id"], "sender": r["sender"], "text": r["text_redacted"], "at": r["created_at"]}
                         for r in rows]}
