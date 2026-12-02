"""A short phrase said while the agent checks things (review T18.C2b).

In a voice turn most of the wait is the model's tool rounds, not its answer (evals/results/voice-latency-stream.md):
the first sentence arrived ~10 s into a ~12 s turn. When the first round asks for tools, this phrase is said at once
from a cached clip, so the customer hears something within about one model round.

The phrase is written here, not by the model, and promises nothing, so no gate has to check it. It is not part of
the agent's reply: it is not shown as a reply, not kept in the history, not stored, and not in the replay audio."""
import logging

log = logging.getLogger("linecare.filler")

PHRASES = {"en": "One moment, I'm checking.", "bg": "Момент, проверявам."}


def phrase(language: str) -> str:
    return PHRASES.get(language, PHRASES["en"])


class FillerVoice:
    """The phrase's audio per (TTS provider, language, voice), synthesised once and then reused. No lock: two turns
    that miss the cache at the same moment both synthesise it, which costs one clip and changes nothing."""

    def __init__(self):
        self._audio: dict = {}

    async def audio(self, provider, language: str, gender: str) -> bytes | None:
        language = language if language in PHRASES else "en"
        key = (provider, language, gender)
        if key not in self._audio:
            audio, problem = await provider.synthesize(PHRASES[language], language, gender)
            if not audio:
                log.warning("Filler voice for %s/%s failed: %s", language, gender, problem)
                return None          # not cached: the next turn tries again
            self._audio[key] = audio
        return self._audio[key]

    async def warm(self, provider, genders) -> None:
        """Synthesise every phrase at start-up, so even the first turn gets it without waiting for the provider."""
        for language in PHRASES:
            for gender in genders:
                try:
                    await self.audio(provider, language, gender)
                except Exception:
                    log.exception("Filler warm-up failed for %s/%s", language, gender)
