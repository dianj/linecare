"""Live handover in the same chat (review T18.E1): after a handover the assistant is silent, the customer and the
operator who claimed the handover write to each other, and a closed handover ends the chat."""
import pytest
from fastapi.testclient import TestClient
from test_helpdesk import CARD

import server
from linecare import db, live_chat
from linecare.handover_queue import QueueError
from linecare.tools.handover import handover_to_human
from mocks.scenarios import DEMO_BY_ACCOUNT

DANIEL = DEMO_BY_ACCOUNT["QN-100001"]


def login(role="operator"):
    client = TestClient(server.app)
    assert client.post("/api/staff/login", json={"token": f"demo-{role}"}).status_code == 200
    return client


@pytest.fixture
def customer(fake_lm):
    """A customer whose chat was handed over, unverified (HO-0001)."""
    client = TestClient(server.app)
    fake_lm.script_rounds([("handover_to_human", {"reason": "customer_request",
                                                  "customer_view": "Wants to talk to a person."})],
                          reply="I am connecting you with a colleague; you are number 1 in the queue.")
    data = client.post("/api/customer/chat", json={"text": "I want to talk to a human"}).json()
    assert data["state"]["handover_id"] == "HO-0001"
    return client


def say(client, text):
    response = client.post("/api/customer/chat", json={"text": text})
    assert response.status_code == 200, response.text
    return response.json()


def test_after_a_handover_the_assistant_is_silent_and_the_message_waits(customer, fake_lm):
    asked = len(fake_lm.requests)
    data = say(customer, "Are you still there?")
    assert data["live"] is True and data["handover_status"] == "queued" and "reply" not in data
    assert len(fake_lm.requests) == asked                     # no model call at all
    operator = login()
    chat = operator.get("/api/operator/handovers/HO-0001/messages").json()
    assert [(m["sender"], m["text"]) for m in chat["messages"]] == [("customer", "Are you still there?")]
    # The streamed (voice reply) form of a turn is refused the same way: plain JSON, no model.
    streamed = customer.post("/api/customer/chat?stream=1", json={"text": "Hello?"})
    assert streamed.headers["content-type"].startswith("application/json") and streamed.json()["live"] is True


def test_the_operator_joins_writes_and_closes(customer, fake_lm):
    operator = login()
    fake_lm.script(reply=CARD)
    assert operator.post("/api/operator/handovers/HO-0001/claim").status_code == 200
    joined = customer.get("/api/customer/live").json()
    assert joined["status"] == "claimed"
    assert [(m["sender"], m["text"]) for m in joined["messages"]] == [("system", "A colleague has joined the chat.")]

    sent = operator.post("/api/operator/handovers/HO-0001/messages", json={"text": "Hi, I'm Anna. How can I help?"})
    assert sent.status_code == 200
    after = joined["messages"][-1]["id"]
    new = customer.get(f"/api/customer/live?after={after}").json()["messages"]
    assert [(m["sender"], m["text"]) for m in new] == [("operator", "Hi, I'm Anna. How can I help?")]
    say(customer, "My internet is down since this morning.")
    seen = operator.get(f"/api/operator/handovers/HO-0001/messages?after={new[-1]['id']}").json()["messages"]
    assert [m["sender"] for m in seen] == ["customer"]
    # The customer's poll shows only the other side: their own messages are already in their chat.
    assert all(m["sender"] != "customer" for m in customer.get("/api/customer/live").json()["messages"])
    assert any(e["action"] == "live_message" and e["reason"] == "HO-0001" for e in db.audit_entries())

    assert operator.post("/api/operator/handovers/HO-0001/close", json={"note": "Explained the outage."}).json()[
        "status"] == "closed"
    ended = customer.get("/api/customer/live").json()
    assert ended["status"] == "closed" and ended["messages"][-1]["sender"] == "system"
    refused = customer.post("/api/customer/chat", json={"text": "One more thing"})
    assert refused.status_code == 409 and refused.json()["error_code"] == "closed"


def test_only_the_operator_who_claimed_it_can_write(customer, fake_lm):
    first, second = login(), login()
    unclaimed = first.post("/api/operator/handovers/HO-0001/messages", json={"text": "Hello"})
    assert unclaimed.status_code == 409 and unclaimed.json()["error_code"] == "not_yours"
    fake_lm.script(reply=CARD)
    first.post("/api/operator/handovers/HO-0001/claim")
    assert second.post("/api/operator/handovers/HO-0001/messages", json={"text": "Hello"}).json()["error_code"] == \
        "not_yours"
    technician = login("technician")
    assert technician.post("/api/operator/handovers/HO-0001/messages", json={"text": "Hi"}).status_code == 403
    assert first.post("/api/operator/handovers/HO-9999/messages", json={"text": "Hi"}).status_code == 404


def test_a_conversation_that_was_not_handed_over_has_no_live_chat():
    assert TestClient(server.app).get("/api/customer/live").status_code == 404


def test_customer_messages_are_stored_redacted(verified):
    session = verified("QN-100001")
    handover_id = handover_to_human(session, reason="customer_request", customer_view="Wants a person.")["handover_id"]
    sent = live_chat.from_customer(handover_id, f"My PIN is {DANIEL.pin}, in case you need it.", session.secrets)
    assert DANIEL.pin not in sent["text"]
    assert DANIEL.pin not in str(live_chat.messages(handover_id))


def test_notices_follow_the_language_of_the_handover(verified):
    session = verified("QN-100003")
    session.message_language = "bg"
    handover_id = handover_to_human(session, reason="customer_request", customer_view="Иска колега.")["handover_id"]
    live_chat.notice(handover_id, "joined")
    assert live_chat.messages(handover_id)["messages"][0]["text"] == "Колега се включи в разговора."
    with pytest.raises(QueueError):
        live_chat.messages("HO-9999")
