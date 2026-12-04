"""Prüfung von Zählerfeldern aus CLI-Ausgaben."""

from __future__ import annotations


def count(value: dict, key: str) -> int:
    number = value.get(key)
    if type(number) is not int or number < 0:
        raise ValueError(f"{key} fehlt/ungueltig")
    return number
