"""Läuft im Interpreter des Paket-.venv; hier stünden Importe wie torch.

Liest die Eingabedatei, schreibt die Zahl ihrer Wörter in die
Ausgabedatei. Fehlt die Eingabe, endet das Skript mit Exit 1.
"""

import sys
from pathlib import Path

source, target = (Path(arg) for arg in sys.argv[1:3])
words = source.read_text(encoding="utf-8").split()
target.write_text(f"{len(words)}\n", encoding="utf-8")
