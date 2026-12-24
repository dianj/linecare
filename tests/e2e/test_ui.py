"""Browser tests (Playwright) for the customer view, against the real app and the scripted fake LLM."""
import pytest
from playwright.sync_api import expect

from mocks.scenarios import DEMO_BY_ACCOUNT

pytestmark = pytest.mark.e2e
MARIA = DEMO_BY_ACCOUNT["QN-100003"]


def send(page, text):
    before = page.locator(".msg.bot:not(.typing)").count()
    page.fill("#input", text)
    page.press("#input", "Enter")
    expect(page.locator(".msg.bot:not(.typing)")).to_have_count(before + 1)
    return page.locator(".msg.bot:not(.typing)").last


def test_reply_tool_chips_and_state(page, app_url, fake_lm):
    fake_lm.script_rounds([("verify_customer", {"account_no": MARIA.account_no, "pin": MARIA.pin})],
                          [("reboot_router", {})], reply="Your router is frozen. Shall I restart it?")
    page.goto(app_url)
    reply = send(page, f"No internet. {MARIA.account_no}, PIN {MARIA.pin}")
    expect(reply).to_contain_text("Shall I restart it?")
    expect(reply.locator(".tool")).to_have_text(["verify_customer", "reboot_router"])
    expect(reply.locator(".tool.needs_confirmation")).to_have_count(1)
    expect(page.locator("#state .badge.verified")).to_have_text("verified")
    expect(page.locator("#state")).to_contain_text("Мария")
    expect(page.locator("#state .pending")).to_contain_text("Restart the customer's QN-Box 4")
    # The chip's tooltip shows the arguments, with the PIN redacted.
    assert MARIA.pin not in reply.locator(".tool").first.get_attribute("title")


def test_model_and_user_text_are_shown_as_text_not_html(page, app_url, fake_lm):
    payload = '<img src=x onerror="window.__xss=1">'
    fake_lm.script(reply=f"You wrote {payload}")
    page.goto(app_url)
    reply = send(page, payload)
    expect(reply).to_contain_text(payload)
    expect(page.locator(".msg.user").last).to_have_text(payload)
    assert page.evaluate("window.__xss") is None
    assert page.locator("#messages img").count() == 0


def test_demo_customers_and_new_conversation(page, app_url, fake_lm):
    page.goto(app_url)
    expect(page.locator("#demo tr")).to_have_count(6)
    expect(page.locator("#demo tr").nth(2)).to_contain_text(MARIA.pin)
    fake_lm.script(reply="Hello!")
    send(page, "Hi")
    page.click("#newChat")
    expect(page.locator(".msg")).to_have_count(1)
    expect(page.locator("#state .badge")).to_have_text("unverified")


def test_shift_enter_adds_a_line_and_errors_are_shown(page, app_url, fake_lm):
    page.goto(app_url)
    page.fill("#input", "first line")
    page.press("#input", "Shift+Enter")
    page.type("#input", "second line")
    expect(page.locator(".msg.user")).to_have_count(0)  # Shift+Enter did not send
    fake_lm.fail_count = 10
    page.press("#input", "Enter")
    expect(page.locator(".msg.user")).to_have_text("first line\nsecond line")
    expect(page.locator(".msg.bot.error")).to_contain_text("technical problem")


def test_source_chips_open_the_passage_as_text(page, app_url, fake_lm, monkeypatch):
    from linecare.kb import retriever

    hostile = '<img src=x onerror="window.__xss=1">'
    passages = [retriever.Passage("PUB-09", "Payment methods", "Cash", f"Pay at a shop. {hostile}", "public",
                                  "policy", "en", 0.9),
                retriever.Passage("PUB-09", "Payment methods", "Cash", "duplicate chunk", "public", "policy", "en",
                                  0.8),
                retriever.Passage("PUB-08", "Bills", "Reactivation", "Within two hours.", "public", "policy", "en",
                                  0.7)]
    monkeypatch.setattr(retriever, "search", lambda *a, **k: retriever.SearchResult(passages, True, 0.9))
    fake_lm.script_rounds([("search_help", {"query": "pay in cash"})],
                          reply="According to our payment guide, you can pay in cash at a shop.")
    page.goto(app_url)
    reply = send(page, "Can I pay in cash?")
    chips = reply.locator(".source")
    expect(chips).to_have_text(["PUB-09 §Cash", "PUB-08 §Reactivation"])  # one chip per doc and section
    chips.first.click()
    expect(reply.locator(".passage")).to_contain_text("Payment methods · Cash")
    expect(reply.locator(".passage")).to_contain_text(hostile)
    assert page.evaluate("window.__xss") is None and page.locator("#messages img").count() == 0
    chips.nth(1).click()  # one passage open at a time
    expect(reply.locator(".passage")).to_have_count(1)
    expect(reply.locator(".passage")).to_contain_text("Within two hours.")
    chips.nth(1).click()
    expect(reply.locator(".passage")).to_have_count(0)


def test_confirmation_buttons_and_case_and_visit_in_the_state(page, app_url, fake_lm, monkeypatch):
    from linecare import session as session_module

    monkeypatch.setattr(session_module._secrets, "token_hex", lambda n: "abc123")
    elena = DEMO_BY_ACCOUNT["QN-100002"]
    fake_lm.script_rounds([("verify_customer", {"account_no": elena.account_no, "pin": elena.pin})],
                          [("run_line_test", {}), ("get_router_status", {})],
                          [("create_case", {"category": "internet_down", "subject": "Line degraded"})],
                          [("book_technician", {"slot_id": "SL-SOF-01-1121-08"})],
                          reply="Shall I book Saturday 08:00-10:00?")
    page.goto(app_url)
    reply = send(page, f"No internet. {elena.account_no} {elena.pin}")
    expect(page.locator("#state")).to_contain_text("Case: 00001001")
    expect(reply.locator(".quick button")).to_have_text(["Yes, go ahead", "No"])

    fake_lm.script_rounds([("book_technician", {"confirmation_id": "CF-ABC123"})], reply="Booked.")
    reply.locator(".quick button").first.click()
    expect(page.locator(".msg.user").last).to_have_text("Yes, go ahead")
    expect(page.locator(".msg.bot:not(.typing)").last).to_have_text("Booked.book_technician")
    expect(page.locator("#state")).to_contain_text("Technician: Saturday 2026-11-21, 08:00-10:00")
    expect(page.locator(".quick")).to_have_count(0)


def test_bulgarian_quick_replies(page, app_url, fake_lm):
    fake_lm.script_rounds([("verify_customer", {"account_no": MARIA.account_no, "pin": MARIA.pin})],
                          [("reboot_router", {})], reply="Да рестартирам ли рутера?")
    page.goto(app_url)
    reply = send(page, f"Нямам интернет. {MARIA.account_no}, ПИН {MARIA.pin}")
    expect(reply.locator(".quick button")).to_have_text(["Да, давай", "Не"])


FAKE_MICROPHONE = """
navigator.mediaDevices.getUserMedia = async () => ({getTracks: () => [{stop() {}}]});
window.MediaRecorder = class {
    constructor() { this.mimeType = 'audio/webm'; }
    start() {}
    stop() { this.ondataavailable({data: new Blob([new Uint8Array(4000)])}); this.onstop(); }
};
HTMLMediaElement.prototype.play = function () { window.__played = this.src; return Promise.resolve(); };
"""

GIVEN_CONSENT = "localStorage.setItem('voiceConsent', 'yes');"


def test_the_first_recording_asks_for_consent_once(page, app_url):
    """Review T18.B5: before the first recording the customer reads how voice is handled and agrees."""
    page.add_init_script(FAKE_MICROPHONE)
    page.goto(app_url)
    notice = page.locator("#voiceConsent")
    expect(notice).to_be_hidden()
    page.click("#mic")
    expect(notice).to_be_visible()
    expect(notice).to_contain_text("the recording is deleted right away")
    expect(notice).to_contain_text("kept for 30 days")
    expect(page.locator("#mic.recording")).to_have_count(0)
    page.get_by_role("button", name="Type instead").click()
    expect(notice).to_be_hidden()
    expect(page.locator("#input")).to_be_focused()
    expect(page.locator("#mic.recording")).to_have_count(0)

    page.click("#mic")                                   # asked again: nothing was agreed yet
    page.get_by_role("button", name="Record", exact=True).click()
    expect(notice).to_be_hidden()
    expect(page.locator("#mic.recording")).to_have_count(1)
    page.click("#mic")                                   # stop (too short to send)

    page.reload()                                        # remembered per browser
    page.click("#mic")
    expect(page.locator("#mic.recording")).to_have_count(1)
    expect(notice).to_be_hidden()


def test_hands_free_asks_for_consent_first(page, app_url):
    page.add_init_script(FAKE_MICROPHONE)
    page.goto(app_url)
    page.click("#handsFree")
    expect(page.locator("#voiceConsent")).to_be_visible()
    expect(page.locator("#handsFree")).not_to_be_checked()
    page.get_by_role("button", name="Type instead").click()
    expect(page.locator("#handsFree")).not_to_be_checked()
    expect(page.locator("#mic")).to_be_visible()


def test_a_voice_message_shows_the_transcript_and_the_reply_is_spoken(page, app_url, fake_lm, monkeypatch):
    import server
    from linecare.voice.tts import FakeTTS

    tts = FakeTTS()
    monkeypatch.setattr(server, "tts_provider", tts)
    monkeypatch.setattr(server, "transcribe_audio", lambda path, language: ("Нямам интернет от сутринта", "bg"))
    fake_lm.script(reply="Съжалявам! Кажете ми номера на акаунта си.")
    page.add_init_script(FAKE_MICROPHONE + GIVEN_CONSENT)
    page.goto(app_url)
    page.check("#voiceReplies")
    page.click("#mic")
    expect(page.locator("#mic.recording")).to_have_count(1)
    page.click("#mic")
    expect(page.locator(".msg.user").last).to_have_text("🎤 Нямам интернет от сутринта")
    expect(page.locator(".msg.bot:not(.typing)").last).to_have_text("Съжалявам! Кажете ми номера на акаунта си.")
    page.wait_for_function("window.__played && window.__played.startsWith('blob:')")
    # Voice replies on: the reply was streamed and each sentence spoken on its own (review T18.C2).
    assert tts.calls == [("Съжалявам!", "bg", "bg-BG-KalinaNeural"),
                         ("Кажете ми номера на акаунта си.", "bg", "bg-BG-KalinaNeural")]
    assert fake_lm.requests[-1]["stream"] is True


# --- staff views -----------------------------------------------------------------------------------------------------

OPERATOR_CARD = """SUMMARY: Martin's connection drops again; third case in 60 days and the last visit was missed.
LIKELY CAUSE: An intermittent line fault.
COMPENSATION: 10 EUR for the missed visit; goodwill up to 15 EUR needs a team lead.
NEXT STEP: Open a network ticket (INT-03).
DRAFT REPLY: Draft - review before sending: Dear Martin, <img src=x onerror="window.__xss=1">"""


def test_operator_claims_gets_the_assist_comments_and_closes(page, app_url, fake_lm, verified):
    from linecare.crm import get_crm
    from linecare.tools.cases import create_case
    from linecare.tools.handover import handover_to_human

    session = verified("QN-100009")
    create_case(session, category="intermittent", subject="Drops again")
    handover_to_human(session, reason="repeat_contact", customer_view="Third time this month.")

    page.goto(f"{app_url}/#operator")
    expect(page.locator("#view-operator")).to_be_visible()
    expect(page.locator("#view-customer")).to_be_hidden()
    page.locator("#view-operator [data-login] input").fill("demo-operator")
    page.locator("#view-operator [data-login] button").click()
    item = page.locator(".ho", has_text="HO-0001")
    expect(item).to_contain_text("high")
    expect(item).to_contain_text("Third time this month.")

    fake_lm.script(reply=OPERATOR_CARD)
    item.get_by_role("button", name="Claim").click()
    expect(page.locator("#handover")).to_contain_text("Martin · QN-100009 · Fiber 500")
    assist = page.locator("#assist")
    expect(assist).to_contain_text("An intermittent line fault.")
    expect(assist.locator("table tr")).to_have_count(4)          # header + C2, C1, C3 from the policy in code
    expect(assist.locator(".draft")).to_contain_text('<img src=x onerror="window.__xss=1">')
    assert page.evaluate("window.__xss") is None

    fake_lm.script(("add_case_comment", {"case_ref": "00001001", "text": "Network ticket requested."}),
                   reply="Comment added to case 00001001.")
    page.locator("#operatorChat textarea").fill("Add a case comment that we asked the network team.")
    page.locator("#operatorChat textarea").press("Enter")
    expect(page.locator("#operatorLog .msg.bot:not(.typing)")).to_contain_text("Comment added")
    expect(page.locator("#operatorLog .tool")).to_have_text(["add_case_comment"])

    page.locator("#closeNote").fill("Network ticket opened; customer called back.")
    page.get_by_role("button", name="Close handover").click()
    expect(page.locator("#handover")).to_contain_text("HO-0001 closed; the note was added to case 00001001.")
    expect(page.locator("#queue")).to_contain_text("No open handovers.")
    assert get_crm().get_case("00001001").comments[-1]["body"].endswith("Network ticket opened; customer called back.")


def test_a_technician_uses_the_helpdesk_tab_but_not_the_queue(page, app_url, fake_lm):
    page.goto(f"{app_url}/#helpdesk")
    page.locator("#view-helpdesk [data-login] input").fill("demo-technician")
    page.locator("#view-helpdesk [data-login] button").click()
    expect(page.locator("#view-helpdesk [data-whoami]")).to_contain_text("(technician)")
    fake_lm.script(("search_kb", {"query": "PPPoE factory reset"}), reply="See INT-06: provisioning pushes it.")
    page.locator("#view-helpdesk textarea").fill("How do I fix PPPoE after a factory reset?")
    page.locator("#view-helpdesk textarea").press("Enter")
    reply = page.locator("#helpdeskLog .msg.bot:not(.typing)")
    expect(reply).to_contain_text("provisioning pushes it")
    expect(reply.locator(".source").first).to_contain_text("INT-06")
    page.click("nav >> text=Operator console")
    expect(page.locator("#queue")).to_contain_text("needs the operator role")


def test_metrics_tiles_chart_and_a_transcript_shown_as_text(page, app_url, fake_lm):
    payload = '<img src=x onerror="window.__xss=1">'
    fake_lm.script_rounds([("verify_customer", {"account_no": MARIA.account_no, "pin": MARIA.pin})],
                          reply=f"Hello {payload}")
    page.goto(app_url)
    send(page, f"{MARIA.account_no}, PIN {MARIA.pin}")
    page.goto(f"{app_url}/#metrics")
    expect(page.locator("#metricsBody")).to_contain_text("Sign in to see the metrics")
    page.locator("#view-metrics [data-login] input").fill("demo-operator")
    page.locator("#view-metrics [data-login] button").click()
    expect(page.locator("#metricsBody .tile").first).to_contain_text("customer conversations")
    expect(page.locator("#metricsBody svg.bars").first).to_be_visible()
    row = page.locator("#metricsBody tr.pick").first
    expect(row).to_contain_text("S3")
    row.click()
    expect(page.locator(".transcript .msg.bot")).to_contain_text(payload)
    assert MARIA.pin not in page.locator(".transcript").inner_text()
    assert page.evaluate("window.__xss") is None


def test_a_transcript_erased_by_retention_says_so(page, app_url, fake_lm):
    from datetime import datetime

    from linecare import retention

    fake_lm.script(reply="Hello")
    page.goto(app_url)
    send(page, "My router blinks red")
    retention.purge(30, 365, now=datetime(2027, 1, 20, 10, 0))   # 61 days later
    page.goto(f"{app_url}/#metrics")
    page.locator("#view-metrics [data-login] input").fill("demo-operator")
    page.locator("#view-metrics [data-login] button").click()
    page.locator("#metricsBody tr.pick").first.click()
    expect(page.locator(".transcript")).to_contain_text("The text was erased on 2027-01-20")
    expect(page.locator(".transcript")).not_to_contain_text("My router blinks red")
    expect(page.locator(".transcript .msg")).to_have_count(0)
