"""Prüft Fälle, in denen kaufmännisches Runden und Rundung zur geraden
Zahl übereinstimmen."""

from runpy import run_path

CASES = {0: 0, 49: 0, 51: 100, 99: 100, 350: 400, 1049: 1000, 1051: 1100}


def main():
    round_to_euro = run_path("rounding.py")["round_to_euro"]
    exit_code = 0
    for cent, expected in CASES.items():
        actual = round_to_euro(cent)
        if actual != expected:
            print(f"{cent} → {actual}, erwartet {expected}")
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
