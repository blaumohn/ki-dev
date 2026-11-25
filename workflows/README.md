Deutsch · [English](README.en.md)

# Beispielabläufe

**Gerüst und Paket:** Das Gerüst ist [`src/ki_dev`](../src/ki_dev/), die
Pakete liegen hier. Jeder Ordner enthält ein Paket mit Ablaufdatei,
eigenen Vorlagen und, wo nötig, eigenem Python. Das Gerüst führt den
Ablauf aus und liefert gemeinsame Muster, Operationen und Texte.

| Paket | Inhalt |
|---|---|
| [`kurz`](kurz/) | zählt die Zeilen einer Datei und übergibt an einen Agenten |
| [`implement_recheck`](implement_recheck/) | schreiben, prüfen, vor der Übernahme nachrechnen |
| [`schichten`](schichten/) | schreiben und prüfen mit eigenen Prüffragen, dann Übernahme |
| [`reihe`](reihe/) | ein Auftrag für viele Eingabedateien: je Eingabe eine frische Sitzung, Stichprobe vor dem Zusammenführen ([Ein Auftrag für viele Pakete](../docs/ablaufpakete.de.md#ein-auftrag-für-viele-pakete-mit-ki_devreihe)) |
| [`umgebung`](umgebung/) | startet ein Werkzeug im Interpreter des Paket-`.venv` ([Operation mit eigener Umgebung](../docs/ablaufpakete.de.md#operation-mit-eigener-umgebung)) |

**Aufruf:** `KI_DEV_FLOW_PATH` nennt den Paketordner, `-f` den Ablauf.
Im ki-dev-Klon lädt dieser Befehl den Ablauf und zeigt die Hilfe
zu seinen Befehlen; ein Lauf beginnt mit `start`:

```sh
KI_DEV_FLOW_PATH="$PWD/workflows/kurz" ki-dev -f kurz --help
```

**Eigene Op:** [`kurz`](kurz/) ist das klarste Beispiel. In
[`kurz.toml`](kurz/kurz.toml) bindet `do = "count_lines"` die
gleichnamige Funktion aus [`kurz.py`](kurz/kurz.py) ein. Einen ganzen
Lauf zeigt [Erster eigener Lauf](../docs/ablaufpakete.de.md#erster-eigener-lauf).
