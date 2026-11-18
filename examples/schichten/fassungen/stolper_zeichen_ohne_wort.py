"""Stolperfassung: Zeichen werden ersetzt, aber nicht als eigenes Wort abgetrennt (Regel 4)."""

import re
import unicodedata

MAX = 30
RESERVED = {"admin", "api", "neu"}
GERMAN = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}
WORDS = {"&": "und", "+": "plus", "%": "prozent", "€": "euro"}


def slugify(title):
    if not isinstance(title, str):
        raise TypeError("title must be a str")
    text = title.lower()
    for letter, spelled in GERMAN.items():
        text = text.replace(letter, spelled)
    text = unicodedata.normalize("NFD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    for sign, word in WORDS.items():
        text = text.replace(sign, word)
    slug = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    if len(slug) > MAX:
        head = slug[: MAX + 1]
        slug = head[: head.rindex("-")] if "-" in head else slug[:MAX]
    if not slug:
        return "ohne-titel"
    if slug in RESERVED:
        slug += "-1"
    return slug
