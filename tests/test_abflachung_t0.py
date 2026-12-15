"""Teststufe T0 der Abflachung (ki-dev-ablauf-urq.19.2), ohne
Modellaufruf: Sitzung B mit 15 erfundenen Agentenabsätzen liegt ganz
vor Sitzung C mit 30 Menschnachrichten; 15 davon enthalten je einen
B-Absatz ohne Marke und einen eigenen Satz, 15 nur einen eigenen Satz.

Gezählt wird in Wörtern von ``matching.words``: „fremd als eigen“ sind
Wörter eingefügter Absätze in ``eigen``-Abschnitten, die Ausbeute ist
der Anteil dieser Wörter in ``fremdprosa`` mit Quelle aus B. Die Texte
sind erfunden: B und die eigenen Sätze bilden ihre Wörter aus
getrennten Silben und teilen nur das Markerwort.
"""

from __future__ import annotations

import random
from datetime import timedelta
from importlib import import_module

import pytest

from tests.abflachung_fixtures import (
    MARK,
    PARAMS,
    PREFIX,
    START,
    ops,
    run_ops,
    write_snapshot,
)

OTHER = "bbbb2222-0000-4000-8000-000000000002"
_RNG = random.Random(192)
_FOREIGN_SYLLABLES = ("ka", "lo", "mi", "ru", "te", "san")
_OWN_SYLLABLES = ("bre", "dov", "gli", "nus", "pha", "wex")


def _invented(syllables, count):
    return " ".join(
        "".join(_RNG.choice(syllables) for _ in range(3))
        for _ in range(count)
    )


PARAGRAPHS = [
    f"{_invented(_FOREIGN_SYLLABLES, 20)} meldet der {MARK}."
    for _ in range(15)
]
SENTENCES = [
    f"Mein {MARK} {_invented(_OWN_SYLLABLES, 8)}." for _ in range(30)
]
# Menschnachricht n von C: gerade n mit eingefügtem Absatz n // 2.
HUMAN = [
    (f"{PARAGRAPHS[n // 2]}\n\n" if n % 2 == 0 else "") + SENTENCES[n]
    for n in range(30)
]


def words(text, start=0, end=None):
    return import_module(f"{ops().__name__}.matching").words(
        text, start, end
    )


def shingles(text):
    norms = [word.norm for word in words(text)]
    k = PARAMS["shingle_words"]
    return {tuple(norms[j : j + k]) for j in range(len(norms) - k + 1)}


@pytest.fixture
def t0(tmp_path):
    directory = tmp_path / "sitzungen"
    directory.mkdir()
    write_snapshot(
        directory,
        [("assistant", text) for text in PARAGRAPHS],
        session_id=OTHER,
        start=START - timedelta(days=1),
    )
    messages = []
    for n, text in enumerate(HUMAN):
        messages.append(("user", text))
        if n < len(HUMAN) - 1:
            messages.append(("assistant", "Verstanden."))
    result = run_ops(
        tmp_path, messages, sitzungen=["sitzungen/*.jsonl"]
    )
    by_message = {}
    for segment in result["abschnitte"]:
        by_message.setdefault(segment["nachricht"], []).append(segment)
    # Menschnachricht n steht an Position 2n + 1.
    return [by_message[f"{PREFIX}#{2 * n + 1}"] for n in range(30)]


def test_own_sentences_share_no_word_sequence_with_session_b():
    foreign = set().union(*(shingles(text) for text in PARAGRAPHS))
    assert all(not shingles(text) & foreign for text in SENTENCES)
    assert all(
        len(words(text)) >= PARAMS["min_words"] for text in PARAGRAPHS
    )


def test_t0_no_foreign_word_is_own_and_most_are_foreign_prose(t0):
    own = recovered = total = 0
    for n in range(0, 30, 2):
        for word in words(HUMAN[n], 0, len(PARAGRAPHS[n // 2])):
            (segment,) = [
                s for s in t0[n] if s["von"] <= word.von < s["bis"]
            ]
            total += 1
            own += segment["klasse"] == "eigen"
            recovered += segment["klasse"] == "fremdprosa" and (
                segment["quelle"].split("_", 1)[1][:8] == OTHER[:8]
            )

    assert own == 0
    assert recovered >= 0.8 * total


def test_t0_messages_without_foreign_text_have_no_foreign_prose(t0):
    for n in range(1, 30, 2):
        assert all(s["klasse"] != "fremdprosa" for s in t0[n])
