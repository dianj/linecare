"""The voice evals' caller and scoring (evals/speech_scoring.py, review T18.C5)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "evals"))

from speech_scoring import spoken, word_errors  # noqa: E402


def test_ids_and_pins_are_said_digit_by_digit_and_dates_in_words():
    assert spoken("No internet. QN-100001, PIN 4821.", "en") == "No internet. Q N 1 0 0 0 0 1, PIN 4 8 2 1."
    assert spoken("Акаунт QN-100003, ПИН 1590.", "bg") == "Акаунт Q N 1 0 0 0 0 3, ПИН 1 5 9 0."
    assert spoken("date of birth 1999-12-18", "en") == "date of birth 18 December 1999"
    assert spoken("роден 1999-03-05", "bg") == "роден 5 март 1999"


def test_asked_again_the_caller_says_the_number_in_groups():
    assert spoken("My account number is QN-100001, PIN 4821.", "en", grouped=True) == \
        "My account number is Q N, 1 0 0, 0 0 1, PIN 4 8 2 1."


def test_word_errors_count_an_account_number_as_one_word():
    assert word_errors("No internet. QN-100001, PIN 4821.", "No internet, QN-100001, pin 4821") == (0, 5)
    assert word_errors("No internet. QN-100001, PIN 4821.", "No internet, QN-10001, PIN-4821.") == (1, 5)
    assert word_errors("Как мога да платя?", "Как мога да си платя") == (1, 4)     # one inserted word
    assert word_errors("QN-100004, PIN 2468.", "QN 1 0 0 0 0 4, PIN 2 4 6 8.") == (0, 3)   # spaced digits
    assert word_errors("QN-100004, PIN 2468.", "QN 1 0 0 0 4, PIN 2468.") == (1, 3)
    assert word_errors("", "") == (0, 0)
