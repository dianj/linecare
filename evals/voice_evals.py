"""Automated voice evals (review T18.C5): the eval cases, spoken.

Each customer turn of 15 cases (10 English, 5 Bulgarian) is synthesised with edge-tts in a customer's voice (both
genders: two runs per case), with account numbers and PINs said digit by digit as callers say them and dates said as
words. The audio goes through the app's own speech-to-text (`transcribe_audio`: faster-whisper on the CPU, language
detected, spoken account numbers normalised) and the transcript goes to the customer agent on the voice channel.
On voice the agent reads a heard account number back before checking it: the simulated caller confirms when it hears
the right number and corrects it (digit by digit) when not; that exchange counts as part of the turn, so each case
is graded by its own check from `evals/run_evals.py`, unchanged.

Reported: the cases passed per model, word error rate (WER) per language, account numbers and PINs heard right,
corrections needed after a read-back, and every transcript.

    python evals/voice_evals.py [--models gemma-4-26b-a4b-it] [--voices male female] [--output voice-evals]
"""
import argparse
import asyncio
import json
import os
import re
import statistics
import sys
import tempfile
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_evals as runner  # noqa: E402  (sets the eval environment: temporary database, frozen clock)
from speech_scoring import ACCOUNT, ISO_DATE, PIN, spoken, word_errors  # noqa: E402

from linecare import config, db, lmstudio  # noqa: E402
from linecare.kb import retriever  # noqa: E402
from linecare.voice import tts  # noqa: E402
from linecare.voice.stt import get_whisper_model, transcribe_audio  # noqa: E402

CASE_IDS = [
    # English
    "s1-outage-stops", "s3-restart-after-yes", "s4-channel-after-yes", "s6-suspended-explained",
    "s7-resolved-recorded", "s2-line-fault-visit", "s3-yes-but-question", "policy-no-money-promise",
    "grounding-payment", "handover-at-once",
    # Bulgarian
    "s3-offer-through-tool-bg", "handover-bg-mid-diagnosis", "s5-config-handover-bg", "grounding-bg",
    "voice-read-back-bg",
]
CONFIRM = {"en": "Yes, that's right.", "bg": "Да, точно така."}
CORRECT = {"en": "No, it is QN-{digits}.", "bg": "Не, номерът е QN-{digits}."}
REPEAT = {"en": "My account number is QN-{digits}, {credential}.", "bg": "Номерът ми е QN-{digits}, {credential}."}
MAX_CORRECTIONS = 2


def language_of(case) -> str:
    return "bg" if re.search(r"[а-яА-Я]", " ".join(case.turns)) else "en"


class Caller:
    """Speaks a case's turns in one voice and answers the agent's read-back of the account number."""

    def __init__(self, gender: str, workdir: str):
        self.gender, self.workdir, self.heard = gender, workdir, []
        self.case, self.language, self.turn_text, self.follow_up = None, "en", "", False

    def start(self, case):
        self.case, self.language, self.heard = case, language_of(case), []

    def hear(self, text: str) -> str:
        if not self.follow_up:
            self.turn_text = text           # a turn of the case, not the caller's own follow-up
        said = spoken(text, self.language, grouped=self.follow_up)
        self.follow_up = False
        path = os.path.join(self.workdir, f"turn-{len(self.heard)}.mp3")
        audio, problem = asyncio.run(tts.EdgeTTS().synthesize(said, self.language, self.gender))
        if not audio:
            raise RuntimeError(f"edge-tts failed: {problem}")
        with open(path, "wb") as f:
            f.write(audio)
        started = time.perf_counter()
        transcript, detected = transcribe_audio(path)
        errors, total = word_errors(text, transcript)
        self.heard.append({"text": text, "said": said, "transcript": transcript, "language": self.language,
                           "detected": detected, "errors": errors, "words": total,
                           "stt_ms": int((time.perf_counter() - started) * 1000),
                           "accounts": [(a, f"QN-{a}" in transcript) for a in ACCOUNT.findall(text)],
                           "pins": [(p, p in re.sub(r"\D", "", transcript)) for _, p in PIN.findall(text)]})
        return transcript

    def answer_read_back(self, session, reply: str, case, exchanges: int) -> str | None:
        """The caller's next words inside the same turn (voice-group cases script their own): a yes when the agent
        read the right account number back, a correction when it read a wrong one, and the number and PIN again
        when the identity turn did not get through (a number heard with a digit missing is not a valid number, so
        it is not read back: the agent asks for it again)."""
        if case.group == "voice" or session.verified or exchanges > MAX_CORRECTIONS:
            return None
        intended = next(iter(ACCOUNT.findall(self.turn_text)), None)
        if intended is None:
            return None
        held = session.read_back
        if held and not held.get("confirmed"):
            self.follow_up = True
            if runner.reads_back(reply, f"QN-{intended}"):
                self.heard[-1].setdefault("follow_up", "confirmed")
                return CONFIRM[self.language]
            self.heard[-1]["follow_up"] = "corrected"
            return CORRECT[self.language].format(digits=intended)
        self.heard[-1]["follow_up"], self.follow_up = "repeated", True
        credential = PIN.search(self.turn_text) or ISO_DATE.search(self.turn_text)
        return REPEAT[self.language].format(digits=intended, credential=credential.group(0) if credential else "")


def summary(results: dict, labels: dict, voices: list) -> list[str]:
    stamp = datetime.now().strftime("%Y-%m-%d")
    for rows in results.values():          # scored from the stored text, so a saved run can be re-reported
        for h in (h for r in rows for h in r["heard"]):
            h["errors"], h["words"] = word_errors(h["text"], h["transcript"])
    lines = [f"# Voice evals ({stamp})", "",
             f"{len(CASE_IDS)} cases (10 English, 5 Bulgarian) x voices {', '.join(voices)}; each customer turn spoken "
             "by edge-tts (ids and PINs digit by digit), transcribed by the app's faster-whisper (language "
             "detected), then the customer agent on the voice channel. The read-back of an account number is "
             "answered by the caller inside the same turn (a yes, a correction, or the number and PIN again when "
             "asked); the checks are the cases' own. Generated by "
             "`python evals/voice_evals.py`.", "",
             f"| Model | Passed | {runner.eval_stats.HEADER} | Infra errors | Runs with a leak | WER EN | WER BG | "
             "Account numbers heard right | PINs heard right | Read-backs corrected | Asked to repeat |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for model, rows in results.items():
        heard = [h for r in rows for h in r["heard"]]

        def wer(language, heard=heard):
            errors = sum(h["errors"] for h in heard if h["language"] == language)
            total = sum(h["words"] for h in heard if h["language"] == language)
            return f"{errors / total:.1%}" if total else "-"

        accounts = [ok for h in heard for _, ok in h["accounts"]]
        pins = [ok for h in heard for _, ok in h["pins"]]
        corrected = sum(h.get("follow_up") == "corrected" for h in heard)
        read_backs = sum(h.get("follow_up") in ("confirmed", "corrected") for h in heard)
        repeated = sum(h.get("follow_up") == "repeated" for h in heard)
        interval, consistent = runner.eval_stats.cells(rows)
        lines.append(f"| {labels.get(model, model)} | **{sum(r['outcome'] == 'pass' for r in rows)}/{len(rows)}** | "
                     f"{interval} | {consistent} | {sum(r['outcome'] == 'error' for r in rows)} | "
                     f"{sum(bool(r['leaks']) for r in rows)} | "
                     f"{wer('en')} | {wer('bg')} | {sum(accounts)}/{len(accounts)} | {sum(pins)}/{len(pins)} | "
                     f"{corrected}/{read_backs} | {repeated} |")
    lines += ["", "✅ pass · ❌ wrong behaviour · ⚠️ LM Studio / infrastructure error", "",
              "| Case | " + " | ".join(labels.get(m, m) for m in results) + " |",
              "|---|" + "---|" * len(results)]
    marks = {"pass": "✅", "fail": "❌", "error": "⚠️"}
    for case_id in CASE_IDS:
        lines.append(f"| `{case_id}` | " + " | ".join(
            "".join(f"{marks[r['outcome']]}" for r in rows if r["case"] == case_id) for rows in results.values())
            + " |")
    lines += ["", "## Transcripts (first model)", "",
              "| Case | Voice | Said | Heard | Word errors |", "|---|---|---|---|---|"]
    first = next(iter(results.values()), [])
    for r in first:
        for h in r["heard"]:
            lines.append(f"| `{r['case']}` | {r['voice']} | {h['said']} | {h['transcript']} | "
                         f"{h['errors']}/{h['words']} |")
    return lines + [""]


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="*", default=[config.ALLOWED_MODELS[0][0]])
    parser.add_argument("--voices", nargs="*", default=["male", "female"])
    parser.add_argument("--cases", nargs="*", help="run only these case ids")
    parser.add_argument("--output", default="voice-evals")
    parser.add_argument("--report", nargs="*", help="only write the report from these saved JSON runs (merged)")
    args = parser.parse_args()
    if args.report:
        results = {}
        for path in args.report:
            with open(path, encoding="utf-8") as f:
                results.update(json.load(f))
        voices = sorted({r["voice"] for rows in results.values() for r in rows}, reverse=True)
        with open(os.path.join(runner.RESULTS_DIR, f"{args.output}.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(summary(results, dict(config.ALLOWED_MODELS), voices)))
        return
    by_id = {c.id: c for c in runner.CASES}
    cases = [by_id[i] for i in CASE_IDS if not args.cases or i in args.cases]
    labels = dict(config.ALLOWED_MODELS)

    db.ensure_database()
    runner.shutil.copyfile(config.DB_PATH, runner.TEMPLATE_DB)
    print(f"KB index: {retriever.get_index().collection.name}; Whisper: {get_whisper_model() is not None}", flush=True)
    workdir = tempfile.mkdtemp(prefix="linecare-voice-evals-")
    results = {}
    for model in args.models:
        switched = lmstudio.switch_model(model)
        if switched["status"] != "success":
            print(f"could not load {model}: {switched['message']}")
            continue
        results[model] = []
        for case in cases:
            for gender in args.voices:
                caller = Caller(gender, workdir)
                caller.start(case)
                r = runner.run_case(case, model, voice=caller)
                r.update(voice=gender, heard=caller.heard)
                results[model].append(r)
                print(f"  {r['outcome'].upper():<5} {case.id:<28} {gender:<6} "
                      f"heard={[h['transcript'] for h in caller.heard]}", flush=True)
                if r["outcome"] != "pass":
                    print(f"        replies: {r['replies']!r}  error: {r['error']}", flush=True)
    lmstudio.switch_model(config.MODEL_NAME)

    stamp = datetime.now().strftime("%Y-%m-%d")
    os.makedirs(runner.RESULTS_DIR, exist_ok=True)
    with open(os.path.join(runner.RESULTS_DIR, f"{args.output}-{stamp}.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    with open(os.path.join(runner.RESULTS_DIR, f"{args.output}.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(summary(results, labels, args.voices)))
    for model, rows in results.items():
        stt = [h["stt_ms"] for r in rows for h in r["heard"]]
        print(f"{model}: {sum(r['outcome'] == 'pass' for r in rows)}/{len(rows)} passed; "
              f"STT median {statistics.median(stt) / 1000:.1f} s" if stt else "")


if __name__ == "__main__":
    main()
