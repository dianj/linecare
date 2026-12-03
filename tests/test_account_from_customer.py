"""verify_customer checks only an account number the customer gave (review T18.D2). Found by the simulated
customers: asked only for a PIN, Gemma checked it against "QN-100042", the example number of its instructions,
which is another customer's account; two more misses would have locked that customer out."""
import pytest
from fastapi.testclient import TestClient

import server
from linecare import db
from linecare.voice.speech_text import accounts_in
from mocks.scenarios import DEMO_BY_ACCOUNT

OLIVER = DEMO_BY_ACCOUNT["QN-100004"]
EXAMPLE = "QN-100042"     # in the prompt and the tool schema; a real (random) customer of the seeded data


def chat(client, text):
    response = client.post("/api/customer/chat", json={"text": text})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(("text", "accounts"), [
    ("QN-100004, PIN 2468", {"QN-100004"}),
    ("QN-100004 2468", {"QN-100004"}),
    ("my account is 100004", {"QN-100004"}),
    ("Q N 1 0 0 0 0 4, PIN 2 4 6 8", {"QN-100004"}),
    ("QN 100 004", {"QN-100004"}),
    ("кю ен едно нула нула нула нула четири", {"QN-100004"}),
    ("PIN 2468", set()),
    ("QN-1000045", set()),
    ("born 1999-12-18", set()),
])
def test_account_numbers_in_a_customer_message(text, accounts):
    assert accounts_in(text) == accounts


def test_an_account_number_the_customer_never_gave_is_not_checked(fake_lm):
    client = TestClient(server.app)
    fake_lm.script_rounds([("verify_customer", {"account_no": EXAMPLE, "pin": "2486"})],
                          reply="Could you also give me your account number?")
    data = chat(client, "My Wi-Fi is slow. My PIN is 2486")
    assert [c["status"] for c in data["tool_calls"]] == ["blocked"]
    assert "account_not_from_customer" in fake_lm.requests[-1]["messages"][-1]["content"]
    # Nothing was checked: no attempt counted in this conversation, none against the other customer's account.
    assert data["state"]["identity"] == "unverified"
    session = next(iter(server.sessions.values()))["session"]
    assert session.failed_attempts == 0
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM identity_locks WHERE account_no = ?", (EXAMPLE,)).fetchone()[0] == 0

    # The number given in a later turn is checked, with the PIN from that turn.
    fake_lm.script_rounds([("verify_customer", {"account_no": OLIVER.account_no, "pin": OLIVER.pin})],
                          reply="Thanks, Oliver.")
    data = chat(client, f"It's {OLIVER.account_no}, PIN {OLIVER.pin}")
    assert data["state"]["identity"] == "verified"


def test_a_number_from_an_earlier_turn_still_counts(fake_lm):
    client = TestClient(server.app)
    fake_lm.script(reply="And your PIN or date of birth?")
    chat(client, f"Account {OLIVER.account_no}, the Wi-Fi is slow.")
    fake_lm.script_rounds([("verify_customer", {"account_no": OLIVER.account_no, "pin": OLIVER.pin})],
                          reply="Thanks, Oliver.")
    assert chat(client, f"PIN {OLIVER.pin}")["state"]["identity"] == "verified"
