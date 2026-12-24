"""Hands-free voice turns (review T18.C3): the browser detects speech start and end (ui/handsfree.js), sends the turn
as WAV without a click, and stops the agent's voice when the customer talks over it (barge-in).

The detector's logic is tested on made-up loudness values; the whole path runs on a fake microphone: a real Web
Audio oscillator whose volume the test turns up ("speaking") and down ("silence")."""
import io
import wave

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect

import server

pytestmark = pytest.mark.e2e

QUIET, VOICE, ECHO = 0.002, 0.1, 0.02


def detect(page, levels, options=None):
    """Feed (level, playing) frames of 20 ms to a TurnDetector in the page; return {frame index: event}."""
    events = page.evaluate("""async ([levels, options]) => {
        const {TurnDetector} = await import('/ui/handsfree.js');
        const detector = new TurnDetector(options || {});
        const events = {};
        levels.forEach(([level, playing], i) => { const e = detector.feed(level, playing); if (e) events[i] = e; });
        return events;
    }""", [levels, options])
    return {int(i): event for i, event in events.items()}


def frames(level, ms, playing=False):
    return [[level, playing]] * (ms // 20)


def test_speech_starts_after_160_ms_and_the_turn_ends_after_900_ms_of_silence(page, app_url):
    page.goto(app_url)
    events = detect(page, frames(QUIET, 1000) + frames(VOICE, 1000) + frames(QUIET, 1200))
    assert events == {50 + 7: "start", 50 + 50 + 44: "end"}


def test_a_short_sound_is_dropped_and_a_pause_inside_a_sentence_does_not_end_the_turn(page, app_url):
    page.goto(app_url)
    click = detect(page, frames(QUIET, 400) + frames(VOICE, 200) + frames(QUIET, 1200))
    assert list(click.values()) == ["start", "drop"]
    pause = detect(page, frames(QUIET, 400) + frames(VOICE, 600) + frames(QUIET, 500) + frames(VOICE, 600)
                   + frames(QUIET, 1200))
    assert list(pause.values()) == ["start", "end"]


def test_while_the_agent_speaks_its_echo_does_not_count_as_speech_but_a_real_voice_does(page, app_url):
    page.goto(app_url)
    assert detect(page, frames(QUIET, 400) + frames(ECHO, 1000)) != {}                      # agent silent: speech
    assert detect(page, frames(QUIET, 400) + frames(ECHO, 1000, playing=True)) == {}       # agent speaking: echo
    barge = detect(page, frames(QUIET, 400) + frames(VOICE, 400, playing=True))
    assert barge == {20 + 14: "start"}                                                     # 300 ms, not 160 ms


def test_the_noise_floor_follows_a_noisy_room(page, app_url):
    page.goto(app_url)
    # The first 300 ms only calibrate: a 0.03 hum from the start becomes the floor and is never speech, although it
    # is above the 0.012 minimum. A voice over it still is.
    assert detect(page, frames(0.03, 3000)) == {}
    assert list(detect(page, frames(0.03, 3000) + frames(VOICE, 400)).values()) == ["start"]
    # A room that gets louder later: quiet frames move the floor up, so a slowly rising hum is not speech either.
    rising = [[0.004 + 0.00001 * i, False] for i in range(300)]
    assert detect(page, rising) == {}


def test_the_recording_is_16_bit_mono_wav(page, app_url):
    page.goto(app_url)
    header = page.evaluate("""async () => {
        const {encodeWav} = await import('/ui/handsfree.js');
        const blob = encodeWav(new Float32Array([0, 0.5, -1, 1]), 16000);
        return Array.from(new Uint8Array(await blob.arrayBuffer()));
    }""")
    with wave.open(io.BytesIO(bytes(header))) as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes()) == (1, 2, 16000, 4)


def test_only_the_two_hands_free_scripts_are_served():
    client = TestClient(server.app)
    script = client.get("/ui/handsfree.js")
    assert script.status_code == 200 and script.headers["content-type"].startswith("text/javascript")
    assert client.get("/ui/pcm-capture.worklet.js").status_code == 200
    assert client.get("/ui/server.py").status_code == 404
    assert client.get("/ui/..%2Fserver.py").status_code == 404


# --- the whole path on a fake microphone ---------------------------------------------------------------------------

OSCILLATOR_MICROPHONE = """
navigator.mediaDevices.getUserMedia = async () => {
    const ctx = new AudioContext();
    const tone = ctx.createOscillator();
    tone.frequency.value = 220;
    const gain = ctx.createGain();
    gain.gain.value = 0;
    const out = ctx.createMediaStreamDestination();
    tone.connect(gain).connect(out);
    tone.start();
    await ctx.resume();
    window.__mic = gain.gain;               // the test sets .value: 0 = silence, 0.3 = "speaking"
    return out.stream;
};
window.__paused = 0;
HTMLMediaElement.prototype.play = function () { window.__played = this.src; return Promise.resolve(); };
HTMLMediaElement.prototype.pause = function () { window.__paused += 1; };
"""


@pytest.fixture
def heard(monkeypatch):
    """The recordings the server received, as (file suffix, seconds of audio)."""
    from linecare.voice.tts import FakeTTS

    got = []

    def transcribe(path, language):
        with wave.open(path) as wav:
            got.append((path[-4:], wav.getnframes() / wav.getframerate()))
        return "My internet is down", "en"

    monkeypatch.setattr(server, "transcribe_audio", transcribe)
    monkeypatch.setattr(server, "tts_provider", FakeTTS())
    return got


def speak(page, seconds):
    page.evaluate("window.__mic.value = 0.3")
    page.wait_for_timeout(int(seconds * 1000))
    page.evaluate("window.__mic.value = 0")


def test_hands_free_sends_a_turn_when_the_customer_stops_speaking(page, app_url, fake_lm, heard):
    fake_lm.script(reply="Sorry to hear that. What is your account number?")
    page.add_init_script(OSCILLATOR_MICROPHONE + "localStorage.setItem('voiceConsent', 'yes');")
    page.goto(app_url)
    page.check("#handsFree")
    expect(page.locator("#hint")).to_have_text("Hands-free: just speak.")
    expect(page.locator("#mic")).to_be_hidden()
    assert page.is_checked("#voiceReplies")
    page.wait_for_timeout(500)                       # the floor learns the (silent) room
    speak(page, 1.2)
    expect(page.locator(".msg.user").last).to_have_text("🎤 My internet is down")
    expect(page.locator(".msg.bot:not(.typing)").last).to_have_text(
        "Sorry to hear that. What is your account number?")
    # One WAV: the speech, the pre-roll before the detector was sure, and the trailing silence.
    assert len(heard) == 1 and heard[0][0] == ".wav" and 1.2 <= heard[0][1] <= 2.6


def test_talking_over_the_reply_stops_it_and_starts_the_next_turn(page, app_url, fake_lm, heard):
    fake_lm.script(reply="Sorry to hear that. Let me explain a few things you can try at home first.")
    fake_lm.script(reply="Of course. What is your account number?")
    page.add_init_script(OSCILLATOR_MICROPHONE + "localStorage.setItem('voiceConsent', 'yes');")
    page.goto(app_url)
    page.check("#handsFree")
    page.wait_for_timeout(500)
    speak(page, 1.0)
    page.wait_for_function("window.__played && window.__played.startsWith('blob:')")   # the agent is speaking
    paused = page.evaluate("window.__paused")
    speak(page, 1.0)                                                                    # the customer talks over it
    page.wait_for_function(f"window.__paused > {paused}")
    expect(page.locator(".msg.bot:not(.typing)").last).to_have_text("Of course. What is your account number?")
    assert len(heard) == 2


def test_turning_hands_free_off_releases_the_microphone(page, app_url, heard):
    page.add_init_script(OSCILLATOR_MICROPHONE + "localStorage.setItem('voiceConsent', 'yes');")
    page.goto(app_url)
    page.check("#handsFree")
    expect(page.locator("#hint")).to_have_text("Hands-free: just speak.")
    page.uncheck("#handsFree")
    expect(page.locator("#mic")).to_be_visible()
    expect(page.locator("#hint")).to_have_text("")
