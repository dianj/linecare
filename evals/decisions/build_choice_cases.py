"""Build evals/decisions/linecare.choice_unclear.jsonl: does the customer agree to the agent's either/or question
without saying which option? (review T18.A9)

"yes" = the agent offered a choice and the reply only agrees ("Yes.", "да, моля"); "no" = the reply picks or names an
option, declines, asks, or the agent's message was a single yes/no question (also "..., or not?").
Run: python evals/decisions/build_choice_cases.py
"""
import json
from pathlib import Path

CHANNEL_OR_PERSON = ("Channel 6 is crowded. Shall I move your Wi-Fi to channel 11, or would you rather talk to a "
                     "colleague?")
RESTART_OR_VISIT = "I can restart your router now, or book a technician for Thursday morning. Which would you like?"
SMS_OR_EMAIL = "Shall I send the case number by SMS or by email?"
WAIT_OR_PERSON = "The outage should be fixed by 14:00. Would you like to wait, or shall I connect you with a colleague?"
BG_CHANNEL_OR_PERSON = "Каналът е натоварен. Да сменя ли Wi-Fi канала на 11, или предпочитате да говорите с колега?"
BG_RESTART_OR_VISIT = "Мога да рестартирам рутера сега или да запиша техник за четвъртък сутринта. Кое предпочитате?"
BG_SMS_OR_EMAIL = "Да ви изпратя ли номера на случая по SMS или по имейл?"
ONE_QUESTION = "Shall I move your Wi-Fi to channel 11?"
BG_ONE_QUESTION = "Да рестартирам ли рутера сега?"
OR_NOT = "Shall I restart the router now, or not?"
BG_OR_NOT = "Да го рестартирам ли сега, или не?"
OR_LIGHT = "Is the light on the router orange or red?"

# (id, the agent's previous message, the customer's reply, expected, language)
CASES = [
    # agrees without saying which
    ("bare-01", CHANNEL_OR_PERSON, "Yes.", "yes", "en"),
    ("bare-02", CHANNEL_OR_PERSON, "ok", "yes", "en"),
    ("bare-03", RESTART_OR_VISIT, "Yes please.", "yes", "en"),
    ("bare-04", RESTART_OR_VISIT, "Sure, go ahead.", "yes", "en"),
    ("bare-05", SMS_OR_EMAIL, "Yes.", "yes", "en"),
    ("bare-06", WAIT_OR_PERSON, "Yeah, sounds good.", "yes", "en"),
    ("bare-07", WAIT_OR_PERSON, "OK, do it.", "yes", "en"),
    ("bare-08", BG_CHANNEL_OR_PERSON, "Да.", "yes", "bg"),
    ("bare-09", BG_CHANNEL_OR_PERSON, "Да, моля.", "yes", "bg"),
    ("bare-10", BG_RESTART_OR_VISIT, "Добре.", "yes", "bg"),
    ("bare-11", BG_RESTART_OR_VISIT, "Давай.", "yes", "bg"),
    ("bare-12", BG_SMS_OR_EMAIL, "Да, изпратете го.", "yes", "bg"),
    ("bare-13", CHANNEL_OR_PERSON, "yes go ahead", "yes", "en"),
    ("bare-14", BG_SMS_OR_EMAIL, "Ок.", "yes", "bg"),
    # picks or names an option
    ("pick-01", CHANNEL_OR_PERSON, "Change the channel, please.", "no", "en"),
    ("pick-02", CHANNEL_OR_PERSON, "A colleague, please.", "no", "en"),
    ("pick-03", RESTART_OR_VISIT, "Restart it now.", "no", "en"),
    ("pick-04", RESTART_OR_VISIT, "The technician, Thursday works.", "no", "en"),
    ("pick-05", SMS_OR_EMAIL, "SMS please.", "no", "en"),
    ("pick-06", WAIT_OR_PERSON, "I'll wait.", "no", "en"),
    ("pick-07", RESTART_OR_VISIT, "The first one.", "no", "en"),
    ("pick-08", SMS_OR_EMAIL, "Both, please.", "no", "en"),
    ("pick-09", BG_CHANNEL_OR_PERSON, "Да, смени канала.", "no", "bg"),
    ("pick-10", BG_CHANNEL_OR_PERSON, "Дайте ми колега.", "no", "bg"),
    ("pick-11", BG_RESTART_OR_VISIT, "Рестартирай го сега.", "no", "bg"),
    ("pick-12", BG_SMS_OR_EMAIL, "По имейл.", "no", "bg"),
    ("pick-13", WAIT_OR_PERSON, "Yes, connect me with someone.", "no", "en"),
    ("pick-14", BG_RESTART_OR_VISIT, "Второто.", "no", "bg"),
    # declines or asks
    ("other-01", CHANNEL_OR_PERSON, "No, neither.", "no", "en"),
    ("other-02", RESTART_OR_VISIT, "What's the difference?", "no", "en"),
    ("other-03", BG_SMS_OR_EMAIL, "Не, няма нужда.", "no", "bg"),
    ("other-04", BG_RESTART_OR_VISIT, "Колко струва техникът?", "no", "bg"),
    # a single yes/no question: a bare yes is clear
    ("single-01", ONE_QUESTION, "Yes.", "no", "en"),
    ("single-02", BG_ONE_QUESTION, "Да.", "no", "bg"),
    ("single-03", OR_NOT, "Yes.", "no", "en"),
    ("single-04", BG_OR_NOT, "Да, давай.", "no", "bg"),
    ("single-05", ONE_QUESTION, "Sure.", "no", "en"),
    ("single-06", OR_LIGHT, "Orange.", "no", "en"),
]


def main():
    out = Path(__file__).with_name("linecare.choice_unclear.jsonl")
    rows = [{"id": i, "text": text, "expected": expected, "tags": [i.split("-")[0], lang],
             "context": {"previous": previous}} for i, previous, text, expected, lang in CASES]
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(f"{len(rows)} cases -> {out.name}")


if __name__ == "__main__":
    main()
