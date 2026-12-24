"""Retention (review T18.B5): conversation text is erased after RETENTION_DAYS, the numbers stay for the metrics;
the staff access log has its own, longer period (AUDIT_RETENTION_DAYS)."""
import asyncio
import json
from datetime import datetime

from fastapi.testclient import TestClient

from linecare import config, db, metrics, retention

NOW = datetime(2026, 11, 20, 10, 0)          # the frozen test clock


def at(monkeypatch, when: str):
    monkeypatch.setattr(config, "FROZEN_NOW", when)


def conversation(monkeypatch, when: str, *, handover_status: str | None = "closed") -> str:
    """A customer conversation with text, a blocked and an ok tool call, and (optionally) a handover with an assist
    card and live chat messages, all written at `when`."""
    at(monkeypatch, when)
    conv_id = db.new_conversation("customer", "gemma", channel="voice")
    db.update_conversation(conv_id, account_no="QN-100003", outcome="handed_over", language="bg", ended_at=when)
    db.log_turn(conv_id, "user", "Нямам интернет, адрес ул. Шипка 5", stt_ms=900)
    db.log_turn(conv_id, "assistant", "Мария, рестартирах рутера.", "gemma", llm_ms=4000, tools_ms=300, rounds=2,
                tool_calls=[{"name": "reboot_router", "arguments": {"note": "Мария"}, "status": "blocked",
                             "summary": "blocked: reason=needs_confirmation, offered to Мария", "ms": 5},
                            {"name": "run_line_test", "arguments": {}, "status": "ok", "summary": "sync ok", "ms": 80}])
    if handover_status:
        with db.connect() as conn:
            conn.execute("INSERT INTO handovers (handover_id, conv_id, account_no, created_at, priority, reason, "
                         "summary_json, status) VALUES (?, ?, 'QN-100003', ?, 'normal', 'customer_request', ?, ?)",
                         (f"HO-{conv_id}", conv_id, when,
                          json.dumps({"language": "bg", "customer_view": "Мария е ядосана"}), handover_status))
            conn.execute("INSERT INTO assists VALUES (?, 'ready', ?, ?, ?)",
                         (f"HO-{conv_id}", json.dumps({"draft": "Dear Мария"}), when, when))
            conn.execute("INSERT INTO live_messages (handover_id, sender, text_redacted, created_at) "
                         "VALUES (?, 'customer', 'Обадете ми се на 0888 123 456', ?)", (f"HO-{conv_id}", when))
    at(monkeypatch, NOW.isoformat())
    return conv_id


def rows(sql: str, *params) -> list[dict]:
    with db.connect() as conn:
        return [dict(r) for r in conn.execute(sql, params)]


def test_old_conversation_text_is_erased_and_the_numbers_are_kept(monkeypatch):
    old = conversation(monkeypatch, "2026-10-01T09:00:00")         # 50 days ago
    recent = conversation(monkeypatch, "2026-11-10T09:00:00")      # 10 days ago
    before = metrics.compute()

    removed = retention.purge(30, 365, now=NOW)

    assert removed == {"conversations": 1, "turns": 2, "tool_calls": 2, "handovers": 1, "assists": 1,
                       "live_messages": 1, "audit_log": 0}
    log = db.conversation_log(old)
    assert log["conversation"]["account_no"] is None
    assert log["conversation"]["text_removed_at"] == NOW.isoformat()
    assert log["conversation"]["outcome"] == "handed_over" and log["conversation"]["channel"] == "voice"
    assert [t["text_redacted"] for t in log["turns"]] == ["", ""]
    assert [(t["stt_ms"], t["llm_ms"], t["tools_ms"], t["rounds"]) for t in log["turns"]] == [
        (900, None, None, None), (None, 4000, 300, 2)]
    calls = [(c["tool"], c["status"], c["args_redacted_json"], c["result_summary"], c["ms"]) for c in log["tool_calls"]]
    assert calls == [("reboot_router", "blocked", "{}", "reason=needs_confirmation", 5),
                     ("run_line_test", "ok", "{}", None, 80)]
    handover = rows("SELECT * FROM handovers WHERE conv_id = ?", old)[0]
    assert handover["account_no"] is None and json.loads(handover["summary_json"]) == {"language": "bg"}
    assert handover["reason"] == "customer_request" and handover["status"] == "closed"
    assert rows("SELECT card_json FROM assists WHERE handover_id = ?", f"HO-{old}") == [{"card_json": None}]
    assert rows("SELECT * FROM live_messages WHERE handover_id = ?", f"HO-{old}") == []
    # Nothing of the person is left anywhere in the old conversation's rows.
    dump = json.dumps([log, handover], ensure_ascii=False)
    for personal in ("Мария", "Шипка", "QN-100003", "0888"):
        assert personal not in dump

    # The recent conversation is untouched, and the metrics (aggregates) are the same as before.
    assert db.conversation_log(recent)["turns"][0]["text_redacted"].startswith("Нямам интернет")
    assert rows("SELECT COUNT(*) AS n FROM live_messages WHERE handover_id = ?", f"HO-{recent}") == [{"n": 1}]
    after = metrics.compute()
    assert {k: v for k, v in after.items() if k != "recent"} == {k: v for k, v in before.items() if k != "recent"}

    assert retention.purge(30, 365, now=NOW)["conversations"] == 0      # done once only


def test_an_open_handover_keeps_its_conversation(monkeypatch):
    for status in ("queued", "claimed"):
        conv_id = conversation(monkeypatch, "2026-09-01T09:00:00", handover_status=status)
        retention.purge(30, 365, now=NOW)
        assert db.conversation_log(conv_id)["conversation"]["text_removed_at"] is None, status


def test_last_activity_counts_not_the_start(monkeypatch):
    conv_id = conversation(monkeypatch, "2026-09-01T09:00:00", handover_status=None)
    at(monkeypatch, "2026-11-15T09:00:00")
    db.log_turn(conv_id, "user", "Still there?")                    # the customer came back 5 days ago
    at(monkeypatch, NOW.isoformat())
    retention.purge(30, 365, now=NOW)
    assert db.conversation_log(conv_id)["conversation"]["text_removed_at"] is None


def test_the_audit_log_has_its_own_period(monkeypatch):
    for when in ("2025-10-01T09:00:00", "2026-09-01T09:00:00"):       # 415 and 80 days ago
        at(monkeypatch, when)
        db.audit("op1", "operator", "read_conversation", "QN-100003", when)
    at(monkeypatch, NOW.isoformat())
    assert retention.purge(30, 365, now=NOW)["audit_log"] == 1
    assert [e["reason"] for e in db.audit_entries("QN-100003")] == ["2026-09-01T09:00:00"]


def test_zero_keeps_everything(monkeypatch):
    conv_id = conversation(monkeypatch, "2025-01-01T09:00:00")
    at(monkeypatch, "2020-01-01T09:00:00")
    db.audit("op1", "operator", "read_conversation", "QN-100003", "old")
    at(monkeypatch, NOW.isoformat())
    assert retention.purge(0, 0, now=NOW) == {}
    assert db.conversation_log(conv_id)["turns"][0]["text_redacted"] != ""
    assert len(db.audit_entries("QN-100003")) == 1


def test_the_purge_runs_at_start_up_and_then_daily(monkeypatch):
    calls, sleeps = [], []
    monkeypatch.setattr(retention, "purge", lambda days, audit_days: calls.append((days, audit_days)) or {})

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 2:
            raise asyncio.CancelledError

    monkeypatch.setattr(retention.asyncio, "sleep", fake_sleep)
    try:
        asyncio.run(retention.run_daily())
    except asyncio.CancelledError:
        pass
    assert calls == [(config.RETENTION_DAYS, config.AUDIT_RETENTION_DAYS)] * 2 and sleeps == [86400, 86400]


def test_a_failed_purge_is_tried_again_the_next_day(monkeypatch):
    sleeps = []

    def broken(days, audit_days):
        raise RuntimeError("database is locked")

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        raise asyncio.CancelledError

    monkeypatch.setattr(retention, "purge", broken)
    monkeypatch.setattr(retention.asyncio, "sleep", fake_sleep)
    try:
        asyncio.run(retention.run_daily())
    except asyncio.CancelledError:
        pass
    assert sleeps == [86400]


def test_the_defaults_and_the_customer_state_tell_the_period():
    import server

    assert (config.RETENTION_DAYS, config.AUDIT_RETENTION_DAYS) == (30, 365)
    assert TestClient(server.app).get("/api/customer/state").json()["retention_days"] == 30


def test_the_staff_transcript_says_when_the_text_was_removed(monkeypatch):
    import server

    conv_id = conversation(monkeypatch, "2026-09-01T09:00:00")
    retention.purge(30, 365, now=NOW)
    client = TestClient(server.app)
    client.post("/api/staff/login", json={"token": "demo-operator"})
    data = client.get(f"/api/conversations/{conv_id}").json()
    assert data["conversation"]["text_removed_at"] == NOW.isoformat()
