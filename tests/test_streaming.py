"""Streamed replies for voice (review T18.C2): the model's answer arrives sentence by sentence, each sentence is
spoken as soon as it is complete, and the customer hears the start of the reply while the rest is generated.
The gates still decide first: the "wants a person" gate before the first sentence, the confirmation gate inside the
tool calls (which finish before the final answer starts)."""
import asyncio
import base64
import json

from fastapi.testclient import TestClient
from test_wants_human_gate import gate  # noqa: F401  (fixture)

import server
from linecare import config
from linecare.agents.customer import HANDOVER_REPLY, run_customer_turn
from linecare.agents.loop import run_tool_loop
from linecare.voice import tts
from linecare.voice.sentences import SentenceStream


def split(*pieces):
    stream, out = SentenceStream(), []
    for piece in pieces:
        out += stream.feed(piece)
    return out, stream.flush()


# --- sentence splitting -----------------------------------------------------------------------------------------

def test_sentences_are_cut_at_their_end_as_the_text_arrives():
    out, rest = split("I am sorry to hear that your inter", "net is down. Let me che", "ck the area! Is it ", "OK?")
    assert out == ["I am sorry to hear that your internet is down.", "Let me check the area!"]
    assert rest == "Is it OK?"


def test_short_pieces_wait_for_the_next_sentence():
    # A list number, an abbreviation or "Hi." alone would be a choppy clip of its own.
    out, rest = split("Hi. ", "Your account QN-100001 is active, e.g. no unpaid bills. 1. Restart the router. ")
    assert out == ["Hi. Your account QN-100001 is active, e.g. no unpaid bills.", "1. Restart the router."]
    assert rest == ""


def test_a_line_break_ends_a_sentence_and_bulgarian_works_the_same():
    out, rest = split("Съжалявам за неудобството, проверявам района\n",
                      "Има авария в София… Ще бъде отстранена до 18 ч.")
    assert out == ["Съжалявам за неудобството, проверявам района", "Има авария в София…"]
    assert rest == "Ще бъде отстранена до 18 ч."


def test_numbers_and_decimals_are_not_cut():
    out, rest = split("The speed is 2.5 times lower than the 100.5 Mbit/s plan. ")
    assert out == ["The speed is 2.5 times lower than the 100.5 Mbit/s plan."] and rest == ""


# --- the tool loop --------------------------------------------------------------------------------------------

def test_the_loop_streams_only_text_and_keeps_the_same_history(fake_lm):
    fake_lm.script(("check_outage", {"service": "internet"}), reply="There is no outage. Please restart the router.")
    pieces, history = [], [{"role": "user", "content": "Is there an outage?"}]
    msg, rounds, _ = run_tool_loop(model=config.MODEL_NAME, system_prompt=lambda: "s", tools=[], history=history,
                                   execute=lambda name, args: json.dumps({"status": "ok"}), on_text=pieces.append)
    assert "".join(pieces) == msg.content == "There is no outage. Please restart the router."
    assert rounds == 1 and history[1]["tool_calls"][0]["function"]["name"] == "check_outage"
    assert json.loads(history[1]["tool_calls"][0]["function"]["arguments"]) == {"service": "internet"}
    assert fake_lm.requests[0]["stream"] is True


# --- a customer turn --------------------------------------------------------------------------------------------

def test_a_streamed_turn_gives_the_reply_as_sentences(new_session, fake_lm):
    reply = "I checked your area. There is no outage in Sofia right now. Please restart the router."
    fake_lm.script(("check_outage", {"service": "internet"}), reply=reply)
    sentences = []
    result = run_customer_turn(new_session(), "Is there an outage in Sofia?", config.MODEL_NAME,
                               on_sentence=sentences.append)
    assert sentences == ["I checked your area.", "There is no outage in Sofia right now.",
                         "Please restart the router."]
    assert " ".join(sentences) == result.reply == reply


def test_text_before_a_tool_call_is_spoken_and_kept_in_the_reply(new_session, fake_lm):
    fake_lm.script_preamble("One moment, I am checking the area.", "check_outage", {"service": "internet"},
                            reply="There is no outage right now.")
    sentences = []
    result = run_customer_turn(new_session(), "Is there an outage?", config.MODEL_NAME, on_sentence=sentences.append)
    # What the customer heard is what the conversation shows and stores.
    assert sentences == ["One moment, I am checking the area.", "There is no outage right now."]
    assert result.reply == "One moment, I am checking the area.\n\nThere is no outage right now."


def test_the_wants_human_gate_decides_before_the_first_sentence(new_session, fake_lm, gate):  # noqa: F811
    fake_lm.script(reply="I can help with that myself. What is your account number?")
    gate.answers.append({"Y": 0.97, "N": 0.03})
    sentences = []
    result = run_customer_turn(new_session(), "I want to talk to a real person.", config.MODEL_NAME,
                               on_sentence=sentences.append)
    position = result.tool_calls[-1]["result"]["queue_position"]
    assert result.reply == HANDOVER_REPLY["en"].format(position=position)
    assert "I can help with that myself." not in " ".join(sentences)     # the agent's own answer never got out
    assert " ".join(sentences) == result.reply


# --- HTTP: NDJSON events with audio per sentence ----------------------------------------------------------------

def events(response):
    return [json.loads(line) for line in response.text.splitlines() if line.strip()]


def test_the_chat_endpoint_streams_text_audio_and_the_final_turn(fake_lm, monkeypatch):
    fake = tts.FakeTTS()
    monkeypatch.setattr(server, "tts_provider", fake)
    fake_lm.script(reply="Hello Maria. Your internet should work again in a few minutes.")
    client = TestClient(server.app)
    response = client.post("/api/customer/chat?stream=1", json={"text": "Hello", "voice": "female"})
    assert response.status_code == 200 and response.headers["content-type"].startswith("application/x-ndjson")
    got = events(response)
    texts = [e["text"] for e in got if e["type"] == "sentence"]
    audio = [e for e in got if e["type"] == "audio"]
    done = got[-1]
    assert texts == ["Hello Maria.", "Your internet should work again in a few minutes."]
    assert [a["index"] for a in audio] == [0, 1] and base64.b64decode(audio[0]["mp3"]) == b"ID3fake-mp3"
    assert done["type"] == "done" and done["reply"] == " ".join(texts) and done["turn_id"]
    assert done["timings"]["first_sentence_ms"] <= done["timings"]["first_audio_ms"]
    assert [c[0] for c in fake.calls] == texts
    # Replaying the reply later is served from the cache: no new synthesis.
    replay = client.post(f"/api/tts/{done['turn_id']}", data={"gender": "female"})
    assert replay.status_code == 200 and len(fake.calls) == 2


def test_a_stalled_streamed_turn_ends_with_the_technical_problem_reply(fake_lm, monkeypatch):
    monkeypatch.setattr(server, "tts_provider", tts.FakeTTS())
    monkeypatch.setattr(config, "TURN_BUDGET_SECONDS", 0.8)
    fake_lm.stream_delay_s = 0.3                          # 8 chunks x 0.3 s: longer than the whole budget
    fake_lm.script(reply="This answer is far too slow to arrive.")
    got = events(TestClient(server.app).post("/api/customer/chat?stream=1", json={"text": "Hello"}))
    done = got[-1]
    assert done["type"] == "done" and done["system_error"] is True
    assert done["reply"] == server.TECHNICAL_PROBLEM["en"]


def test_streaming_refusals_stay_plain_json(fake_lm):
    while server.limiters["chat"].allow("testclient"):    # this client's minute is used up
        pass
    refused = TestClient(server.app).post("/api/customer/chat?stream=1", json={"text": "Hi"})
    assert refused.status_code == 429 and refused.json()["error_code"] == "rate_limited"


def test_a_second_message_while_streaming_is_refused(fake_lm, monkeypatch):
    monkeypatch.setattr(server, "tts_provider", tts.FakeTTS())
    client = TestClient(server.app)
    client.post("/api/customer/chat", json={"text": "Hi"})              # the session exists
    entry = next(iter(server.sessions.values()))
    asyncio.run(entry["lock"].acquire())                                 # a streamed turn is still running
    busy = client.post("/api/customer/chat?stream=1", json={"text": "Hello again"})
    assert busy.status_code == 409 and busy.json()["error_code"] == "busy"


def test_a_failed_sentence_voice_does_not_stop_the_text(fake_lm, monkeypatch):
    class Down:
        async def synthesize(self, text, language, gender):
            return None, "provider down"
    monkeypatch.setattr(server, "tts_provider", Down())
    fake_lm.script(reply="First sentence is here. Second sentence follows.")
    got = events(TestClient(server.app).post("/api/customer/chat?stream=1", json={"text": "Hello"}))
    assert [e["text"] for e in got if e["type"] == "sentence"] == ["First sentence is here.",
                                                                  "Second sentence follows."]
    assert not [e for e in got if e["type"] == "audio"] and got[-1]["voice_failed"] is True


# --- the filler phrase (T18.C2b) ----------------------------------------------------------------------------------
# Most of a voice turn is the model's tool rounds, not the answer (evals/results/voice-latency-stream.md), so the
# customer heard nothing for ~10 s. When the first round asks for tools, a short phrase written in the code ("One
# moment, I'm checking.") is said at once from a cached clip. It promises nothing, so it needs no gate; it is not
# the model's text, so it stays out of the reply, the history and the stored conversation.

def test_the_first_tool_round_asks_for_the_filler_once_before_any_sentence(new_session, fake_lm):
    fake_lm.script_rounds([("check_outage", {"service": "internet"})], [("check_line", {})],
                          reply="There is no outage. Please restart the router.")
    heard = []
    result = run_customer_turn(new_session(), "Is there an outage?", config.MODEL_NAME, channel="voice",
                               on_sentence=heard.append, on_filler=lambda: heard.append("<filler>"))
    assert heard == ["<filler>", "There is no outage.", "Please restart the router."]
    assert "<filler>" not in result.reply


def test_no_filler_when_the_model_speaks_first_or_needs_no_tools(new_session, fake_lm):
    fillers = []
    fake_lm.script_preamble("One moment, I am checking the area.", "check_outage", {"service": "internet"},
                            reply="There is no outage right now.")
    run_customer_turn(new_session(), "Is there an outage?", config.MODEL_NAME, on_sentence=lambda s: None,
                      on_filler=lambda: fillers.append(1))
    fake_lm.script(reply="Hello! How can I help?")
    run_customer_turn(new_session(), "Hi", config.MODEL_NAME, on_sentence=lambda s: None,
                      on_filler=lambda: fillers.append(1))
    assert fillers == []


def test_the_filler_is_heard_first_cached_and_kept_out_of_the_reply(fake_lm, monkeypatch):
    from linecare.voice import filler
    fake = tts.FakeTTS()
    monkeypatch.setattr(server, "tts_provider", fake)
    client = TestClient(server.app)
    for _ in range(2):
        fake_lm.script(("check_outage", {"service": "internet"}), reply="There is no outage in your area.")
        got = events(client.post("/api/customer/chat?stream=1", json={"text": "Is there an outage?"}))
        assert got[0]["type"] == "filler" and got[0]["text"] == filler.PHRASES["en"]
        assert base64.b64decode(got[0]["mp3"]) == b"ID3fake-mp3"
        done = got[-1]
        assert done["reply"] == "There is no outage in your area." and done["timings"]["filler_audio_ms"] is not None
    # Synthesised once for this voice, then served from the cache; replay holds only the reply's own audio.
    assert [c[0] for c in fake.calls].count(filler.PHRASES["en"]) == 1
    entry = next(iter(server.sessions.values()))
    assert entry["replies"][done["turn_id"]]["audio"]["female"] == b"ID3fake-mp3"
    assert all(filler.PHRASES["en"] not in m.get("content", "") for m in entry["session"].history
               if isinstance(m.get("content"), str))


def test_the_filler_speaks_the_customers_language(fake_lm, monkeypatch):
    from linecare.voice import filler
    monkeypatch.setattr(server, "tts_provider", tts.FakeTTS())
    fake_lm.script(("check_outage", {"service": "internet"}), reply="Няма авария във вашия район.")
    got = events(TestClient(server.app).post("/api/customer/chat?stream=1",
                                             json={"text": "Има ли авария в района ми?"}))
    assert got[0]["type"] == "filler" and got[0]["text"] == filler.PHRASES["bg"] == "Момент, проверявам."
