"""What a simulated caller says and how a transcript is scored (evals/voice_evals.py, review T18.C5). Pure
functions, kept apart so the tests can use them without the eval environment."""
import re

from linecare.voice.speech_text import spoken_account

ACCOUNT = re.compile(r"QN-(\d{6})")
PIN = re.compile(r"(PIN|ПИН),? (\d{4})")
ISO_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
MONTHS = {"en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                 "November", "December"],
          "bg": ["януари", "февруари", "март", "април", "май", "юни", "юли", "август", "септември", "октомври",
                 "ноември", "декември"]}


def spoken(text: str, language: str, grouped: bool = False) -> str:
    """What the caller says: 'QN-100001' -> 'Q N 1 0 0 0 0 1' (asked again: 'Q N, 1 0 0, 0 0 1', slower, in
    groups), 'PIN 4821' -> 'PIN 4 8 2 1', a date in words."""
    if grouped:
        text = ACCOUNT.sub(lambda m: spoken_account(m.group(0)), text)
    text = ACCOUNT.sub(lambda m: "Q N " + " ".join(m.group(1)), text)
    text = PIN.sub(lambda m: f"{m.group(1)} " + " ".join(m.group(2)), text)
    return ISO_DATE.sub(lambda m: f"{int(m.group(3))} {MONTHS[language][int(m.group(2)) - 1]} {m.group(1)}", text)


def words(text: str) -> list[str]:
    """Lower case, punctuation out; digits said one by one are one number ('PIN 1 5 9 0' = 'PIN 1590') and an
    account number stays one word ('QN-100001', also a misheard 'QN 1 0 0 0 1')."""
    text = re.sub(r"(?<!\w)\d(?: \d(?!\w))+", lambda m: m.group(0).replace(" ", ""), text.lower())
    text = re.sub(r"qn[- ]?(\d+)", lambda m: f"qn{m.group(1)}", text)
    return re.findall(r"[\w]+", text)


def word_errors(reference: str, hypothesis: str) -> tuple[int, int]:
    """(substitutions + deletions + insertions, reference words): word-level Levenshtein."""
    ref, hyp = words(reference), words(hypothesis)
    row = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        previous, row[0] = row[0], i
        for j, h in enumerate(hyp, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (r != h))
    return row[-1], len(ref)
