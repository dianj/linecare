"""Retention (review T18.B5): what a customer said is not kept longer than needed.

After RETENTION_DAYS (default 30; 0 = keep everything) since a conversation's last activity, its text is erased:
turn texts, tool arguments and result texts (only a blocked call's `reason=` code is kept), the live chat with the
operator, the handover summary (its language stays) and the operator assist card, and the account number. The rows
with their numbers stay (outcome, channel, language, model, times, latencies, tool names and statuses, handover
reasons), so the metrics stay the same. A conversation with an open handover is not touched.

The staff access log (`audit_log`: who looked at whose data, and why) is kept for AUDIT_RETENTION_DAYS (default 365),
since it exists to answer that question later. Cases and comments live in the CRM (the system of record) and the
internal team tickets are the teams' own records: neither is touched here.

`purge()` runs at start-up and then once a day (server.py lifespan).
"""
import asyncio
import json
import logging
import re
from datetime import datetime, timedelta

from linecare import config, db
from mocks import clock

log = logging.getLogger("linecare")

DAY_SECONDS = 24 * 60 * 60
REASON = re.compile(r"reason=[a-z_]+")

OLD_CONVERSATIONS = """
SELECT c.conv_id FROM conversations c
WHERE c.text_removed_at IS NULL
  AND MAX(c.started_at, COALESCE(c.ended_at, ''),
          COALESCE((SELECT MAX(t.created_at) FROM turns t WHERE t.conv_id = c.conv_id), ''),
          COALESCE((SELECT MAX(m.created_at) FROM live_messages m JOIN handovers h USING (handover_id)
                    WHERE h.conv_id = c.conv_id), '')) < ?
  AND NOT EXISTS (SELECT 1 FROM handovers h WHERE h.conv_id = c.conv_id AND h.status != 'closed')
"""


def _in(ids: list[str]) -> str:
    return ",".join("?" * len(ids))


def _erase(conn, conv_ids: list[str], now: str) -> dict[str, int]:
    marks = _in(conv_ids)
    removed = {"conversations": len(conv_ids)}
    removed["turns"] = conn.execute(f"UPDATE turns SET text_redacted = '' WHERE conv_id IN ({marks})",
                                    conv_ids).rowcount
    calls = conn.execute(f"SELECT id, result_summary FROM tool_calls WHERE turn_id IN "
                         f"(SELECT turn_id FROM turns WHERE conv_id IN ({marks}))", conv_ids).fetchall()
    for call_id, summary in calls:
        reason = REASON.search(summary or "")
        conn.execute("UPDATE tool_calls SET args_redacted_json = '{}', result_summary = ? WHERE id = ?",
                     (reason.group(0) if reason else None, call_id))
    removed["tool_calls"] = len(calls)
    handovers = conn.execute(f"SELECT handover_id, summary_json FROM handovers WHERE conv_id IN ({marks})",
                             conv_ids).fetchall()
    handover_ids = [h for h, _ in handovers]
    for handover_id, summary in handovers:
        language = json.loads(summary or "{}").get("language")
        conn.execute("UPDATE handovers SET summary_json = ?, account_no = NULL WHERE handover_id = ?",
                     (json.dumps({"language": language} if language else {}), handover_id))
    removed["handovers"] = len(handovers)
    marks_h = _in(handover_ids)
    removed["assists"] = conn.execute(
        f"UPDATE assists SET card_json = NULL WHERE handover_id IN ({marks_h}) AND card_json IS NOT NULL",
        handover_ids).rowcount if handover_ids else 0
    removed["live_messages"] = conn.execute(
        f"DELETE FROM live_messages WHERE handover_id IN ({marks_h})", handover_ids).rowcount if handover_ids else 0
    conn.execute(f"UPDATE conversations SET account_no = NULL, text_removed_at = ? WHERE conv_id IN ({marks})",
                 (now, *conv_ids))
    return removed


def purge(days: int, audit_days: int, now: datetime | None = None) -> dict[str, int]:
    """Erase conversation text older than `days` and audit rows older than `audit_days` (0 = keep); returns the
    counts per kind ({} when both are off)."""
    if days <= 0 and audit_days <= 0:
        return {}
    now = now or clock.now()
    removed = {"conversations": 0, "turns": 0, "tool_calls": 0, "handovers": 0, "assists": 0, "live_messages": 0,
               "audit_log": 0}
    with db.connect() as conn:
        if days > 0:
            cutoff = (now - timedelta(days=days)).isoformat()
            conv_ids = [row[0] for row in conn.execute(OLD_CONVERSATIONS, (cutoff,))]
            if conv_ids:
                removed.update(_erase(conn, conv_ids, now.isoformat()))
        if audit_days > 0:
            cutoff = (now - timedelta(days=audit_days)).isoformat()
            removed["audit_log"] = conn.execute("DELETE FROM audit_log WHERE at < ?", (cutoff,)).rowcount
    if any(removed.values()):
        log.info("retention (%d / %d days): %s", days, audit_days, removed)
    return removed


async def run_daily():
    """At start-up, then every 24 hours, until cancelled. A failure is logged and tried again the next day."""
    while True:
        try:
            await asyncio.to_thread(purge, config.RETENTION_DAYS, config.AUDIT_RETENTION_DAYS)
        except Exception:
            log.exception("Retention clean-up failed; trying again tomorrow")
        await asyncio.sleep(DAY_SECONDS)
