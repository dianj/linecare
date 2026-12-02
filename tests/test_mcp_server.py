"""The MCP server (T18.E2): the customer agent's tools for another platform's agent, over an in-memory MCP client.

The rules stay in code, whoever calls: the identity gate, the two-step actions (an offer, then the call with its
confirmation id after a later customer message) and the confirmation gate. MCP requests carry no conversation, so
`customer_message` returns a `conversation_id` that every other call passes.
"""
import asyncio
import json

from mcp.client.client import Client

from linecare.mcp_server import server
from linecare.tool_schemas import CUSTOMER_TOOLS


def run(steps):
    """steps(call) is an async function using call(name, arguments) -> result dict; returns what it returns."""
    async def go():
        async with Client(server, raise_exceptions=True) as client:
            async def call(name, arguments):
                result = await client.call_tool(name, arguments)
                assert not result.is_error, result.content
                return result.structured_content or json.loads(result.content[0].text)
            return await steps(call), await client.list_tools()
    return asyncio.run(go())


def test_the_customer_tools_and_the_turn_tool_are_listed():
    async def nothing(call):
        return None
    _, tools = run(nothing)
    listed = {t.name: t for t in tools.tools}
    assert set(listed) == {t["function"]["name"] for t in CUSTOMER_TOOLS} | {"customer_message"}
    assert listed["verify_customer"].input_schema["required"] == ["account_no", "conversation_id"]
    assert "conversation_id" not in listed["customer_message"].input_schema["required"]
    assert listed["reboot_router"].annotations.destructive_hint is True
    assert listed["get_router_status"].annotations.read_only_hint is True


def test_a_tool_without_a_known_conversation_is_refused():
    async def steps(call):
        return await call("get_router_status", {"conversation_id": "made-up"})
    result, _ = run(steps)
    assert result["status"] == "error" and "customer_message" in result["message"]


def test_account_tools_need_a_verified_customer():
    async def steps(call):
        turn = await call("customer_message", {"text": "Is my router online?"})
        return await call("get_router_status", {"conversation_id": turn["conversation_id"]})
    result, _ = run(steps)
    assert result["status"] == "blocked" and result["reason"] == "identity_required"


def test_a_two_step_action_needs_a_later_customer_message():
    async def steps(call):
        first = await call("customer_message", {"text": "My Wi-Fi is slow in the evenings. QN-100004, PIN 2468."})
        cid = {"conversation_id": first["conversation_id"]}
        verified = await call("verify_customer", {**cid, "account_no": "QN-100004", "pin": "2468"})
        await call("scan_wifi", cid)
        band = {**cid, "band": "2.4 GHz"}
        offer = await call("change_wifi_channel", band)
        too_early = await call("change_wifi_channel", {**band, "confirmation_id": offer["confirmation_id"]})
        turn = await call("customer_message", {**cid, "text": "Yes, change it."})
        done = await call("change_wifi_channel", {**band, "confirmation_id": offer["confirmation_id"]})
        return verified, offer, too_early, turn, done
    (verified, offer, too_early, turn, done), _ = run(steps)
    assert verified["verified"] is True and offer["status"] == "needs_confirmation"
    assert too_early["status"] == "blocked" and too_early["reason"] == "confirm_in_next_turn"
    assert turn["turn"] == 2 and turn["identity"] == "verified" and turn["waiting_for_answer_to"]
    assert done["status"] == "ok"


def test_each_conversation_has_its_own_identity():
    async def steps(call):
        first = await call("customer_message", {"text": "QN-100004, PIN 2468"})
        await call("verify_customer", {"conversation_id": first["conversation_id"], "account_no": "QN-100004",
                                       "pin": "2468"})
        second = await call("customer_message", {"text": "Is my router online?"})
        return first, second, await call("get_router_status", {"conversation_id": second["conversation_id"]})
    (first, second, status), _ = run(steps)
    assert first["conversation_id"] != second["conversation_id"] and status["reason"] == "identity_required"


def test_the_pin_is_not_returned():
    async def steps(call):
        turn = await call("customer_message", {"text": "QN-100004, PIN 2468, my internet is down"})
        return turn, await call("verify_customer", {"conversation_id": turn["conversation_id"],
                                                    "account_no": "QN-100004", "pin": "2468"})
    (turn, verified), _ = run(steps)
    assert "2468" not in json.dumps([turn, verified])
    assert turn["language"] == "en" and turn["channel"] == "chat" and verified["verified"] is True


def test_old_conversations_are_dropped_and_then_refused(monkeypatch):
    from linecare import mcp_server

    monkeypatch.setattr(mcp_server, "MAX_CONVERSATIONS", 2)
    first = mcp_server.call("customer_message", {"text": "hello"})["conversation_id"]
    mcp_server.call("customer_message", {"text": "hello"})
    mcp_server.call("customer_message", {"text": "hello"})
    assert first not in mcp_server.conversations and len(mcp_server.conversations) == 2
    again = mcp_server.call("customer_message", {"text": "still me", "conversation_id": first})
    assert again["status"] == "error" and "start a new conversation" in again["message"]
