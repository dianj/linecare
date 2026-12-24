"""axe-core WCAG 2.1 A/AA checks on every view of the app, with content in it (a guard against regressions)."""
import pytest
from axe import assert_no_axe_violations
from playwright.sync_api import expect

from mocks.scenarios import DEMO_BY_ACCOUNT

pytestmark = pytest.mark.e2e
MARIA = DEMO_BY_ACCOUNT["QN-100003"]


def send(page, log, input_selector, text):
    before = page.locator(f"{log} .msg.bot:not(.typing)").count()
    page.fill(input_selector, text)
    page.press(input_selector, "Enter")
    expect(page.locator(f"{log} .msg.bot:not(.typing)")).to_have_count(before + 1)
    return page.locator(f"{log} .msg.bot:not(.typing)").last


def sign_in(page, view, token):
    page.locator(f"#view-{view} [data-login] input").fill(token)
    page.locator(f"#view-{view} [data-login] button").click()


def test_the_customer_view_has_no_axe_violations(page, app_url, fake_lm, monkeypatch):
    from linecare.kb import retriever

    page.goto(app_url)
    expect(page.locator("#demo tr")).to_have_count(6)
    assert_no_axe_violations(page)  # start: greeting, demo customers, input, mic, voice switch
    page.click("#mic")
    expect(page.locator("#voiceConsent")).to_be_visible()
    assert_no_axe_violations(page)  # the voice consent notice
    page.get_by_role("button", name="Type instead").click()

    passages = [retriever.Passage("PUB-09", "Payment methods", "Cash", "Pay at a shop.", "public", "policy", "en",
                                  0.9)]
    monkeypatch.setattr(retriever, "search", lambda *a, **k: retriever.SearchResult(passages, True, 0.9))
    fake_lm.script_rounds([("search_help", {"query": "pay in cash"})], reply="You can pay in cash at a shop.")
    reply = send(page, "#messages", "#input", "Can I pay in cash?")
    reply.locator(".source").first.click()
    expect(reply.locator(".passage")).to_contain_text("Pay at a shop.")

    fake_lm.script_rounds([("verify_customer", {"account_no": MARIA.account_no, "pin": MARIA.pin})],
                          [("reboot_router", {})], reply="Your router is frozen. Shall I restart it?")
    reply = send(page, "#messages", "#input", f"No internet. {MARIA.account_no}, PIN {MARIA.pin}")
    expect(reply.locator(".quick button")).to_have_count(2)
    expect(page.locator("#state .badge.verified")).to_have_text("verified")
    assert_no_axe_violations(page)  # tool chips, source chip with its passage, quick replies, verified state

    fake_lm.fail_count = 10
    page.fill("#input", "Hello?")
    page.press("#input", "Enter")
    expect(page.locator(".msg.bot.error")).to_contain_text("technical problem")
    assert_no_axe_violations(page)  # the error message


@pytest.mark.parametrize("view", ["operator", "helpdesk", "metrics"])
def test_the_staff_sign_in_forms_have_no_axe_violations(page, app_url, view):
    page.goto(f"{app_url}/#{view}")
    expect(page.locator(f"#view-{view} [data-login] input")).to_be_visible()
    assert_no_axe_violations(page)


def test_the_operator_console_with_a_claimed_handover_has_no_axe_violations(page, app_url, fake_lm, verified):
    from linecare.tools.cases import create_case
    from linecare.tools.handover import handover_to_human

    session = verified("QN-100009")
    create_case(session, category="intermittent", subject="Drops again")
    handover_to_human(session, reason="repeat_contact", customer_view="Third time this month.")

    page.goto(f"{app_url}/#operator")
    sign_in(page, "operator", "demo-operator")
    item = page.locator(".ho", has_text="HO-0001")
    expect(item).to_contain_text("Third time this month.")
    assert_no_axe_violations(page)  # the queue

    fake_lm.script(reply="SUMMARY: Drops again.\nLIKELY CAUSE: A line fault.\nCOMPENSATION: none.\n"
                         "NEXT STEP: Open a network ticket.\nDRAFT REPLY: Draft - review before sending: Dear Martin")
    item.get_by_role("button", name="Claim").click()
    expect(page.locator("#assist")).to_contain_text("A line fault.")
    fake_lm.script(reply="The case is open.")
    send(page, "#operatorLog", "#operatorChat textarea", "Is the case open?")
    assert_no_axe_violations(page)  # claimed handover, assist card, compensation table, operator chat


def test_the_helpdesk_with_an_answer_has_no_axe_violations(page, app_url, fake_lm):
    page.goto(f"{app_url}/#helpdesk")
    sign_in(page, "helpdesk", "demo-technician")
    expect(page.locator("#view-helpdesk [data-whoami]")).to_contain_text("(technician)")
    fake_lm.script(("search_kb", {"query": "PPPoE factory reset"}), reply="See INT-06: provisioning pushes it.")
    reply = send(page, "#helpdeskLog", "#view-helpdesk textarea", "How do I fix PPPoE after a factory reset?")
    expect(reply.locator(".source").first).to_contain_text("INT-06")
    assert_no_axe_violations(page)


def test_the_metrics_with_a_transcript_have_no_axe_violations(page, app_url, fake_lm):
    fake_lm.script_rounds([("verify_customer", {"account_no": MARIA.account_no, "pin": MARIA.pin})], reply="Hello")
    page.goto(app_url)
    send(page, "#messages", "#input", f"{MARIA.account_no}, PIN {MARIA.pin}")
    page.goto(f"{app_url}/#metrics")
    sign_in(page, "metrics", "demo-operator")
    expect(page.locator("#metricsBody svg.bars").first).to_be_visible()
    assert_no_axe_violations(page)  # tiles, bar charts, conversation table
    page.locator("#metricsBody tr.pick").first.click()
    expect(page.locator(".transcript .msg.bot")).to_contain_text("Hello")
    assert_no_axe_violations(page)  # the opened transcript
