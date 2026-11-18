"""Stolperfassung: kürzt hart bei 30 Zeichen, mitten im Wort oder auf einem Bindestrich (Regel 6)."""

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
        text = text.replace(sign, f" {word} ")
    slug = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    if len(slug) > MAX:
        slug = slug[:MAX]
    if not slug:
        return "ohne-titel"
    if slug in RESERVED:
        slug += "-1"
    return slug
