[← README](../README.md#entstehung) · [English](entstehung.en.md)

# Entstehung

Coding-Agenten haben ki-dev umgesetzt und geprüft. Diese Seite zeigt,
was dabei vom Menschen kam: die Beobachtung, die Entscheidung und der
Commit danach. Die Sätze stammen aus den Arbeitssitzungen von
[@blaumohn](https://github.com/blaumohn) mit den Agenten;
Rechtschreibung und Grammatik sind berichtigt, lange Nachrichten
gekürzt; kein Satz ist hinzugefügt.

- [Die Idee](#die-idee)
- [Der Anfang: ein Ablauf von Hand](#der-anfang-ein-ablauf-von-hand)
- [Beobachtung, Entscheidung, Commit](#beobachtung-entscheidung-commit)
- [Warum nicht Gas City](#warum-nicht-gas-city)
- [Wer was gemacht hat](#wer-was-gemacht-hat)
- [Was schiefging](#was-schiefging)
- [Offen](#offen)

## Die Idee

> „Mit Projektverwaltungs-Graph, Rollen und Abläufen kann man mit einer Zustandsmaschine den Kontext für ein Modell geben.“
>
> — blaumohn, 20.11.2026

> „Wenn das Ziel in einem Wald der Angaben liegt, ist der Aufwand, den man braucht, um das Ziel zu verstehen, sehr groß und sogar nicht möglich: zu viel Geräusch über dem Signal.“
>
> — blaumohn, 20.11.2026

> „Die Idee ist ein Modell für das Verfahren: Damit kann man die Projektion geben, die ein Modell braucht.“
>
> — blaumohn, 20.11.2026

ki-dev hält das Arbeitsverfahren als Zustandsmaschine fest. Jeder Agent
bekommt daraus nur den Ausschnitt für seinen Schritt: den Vorgang, seine
Rolle, den Zustand des Ablaufs. Gemeint ist mehr als eine Grenze für
kleine Konten.

## Der Anfang: ein Ablauf von Hand

Der erste Plan vom 27.08.2026 verband vorhandene Werkzeuge:
[Beads](https://github.com/gastownhall/beads) für die Vorgänge,
[Ralphex](https://github.com/umputun/ralphex) für Umsetzung und Review.
In der Planungssitzung dazu fiel der eigentliche Gegenstand auf:

> „Danach gibt es einen Abstimmungskreis zwischen diesem Agenten und einem Schreib-Agenten, einem Agenten mit niedrigerer Leistung. Dieser Abstimmungskreis ist normalerweise vollständig automatisierbar.“
>
> — blaumohn, 27.08.2026

Am 28.08. spielte er diesen Kreis von Hand durch, bevor es Code gab:
Eine Kontrollsitzung prüfte, eine Schreibsitzung schrieb, er trug die
Ausgaben hin und her. Acht Schreibschnitte liefen bis `PASS`; die
Schlussprüfung meldete erst `NEEDS_DECISION`, nach seiner Entscheidung
`PASS`.

> „Ich mache einen Kontrollablauf von Hand: Ich kopiere das Transkript in eine neue Sitzung und ihre Ausgabe zu einem Schreib-Agenten.“
>
> — blaumohn, 28.08.2026

Aus diesem Tag stammen drei Festlegungen, die heute noch gelten:

| Festlegung | Wortlaut vom 28.08.2026 | Heute |
|---|---|---|
| Kontext je Schritt | „Der Schreibagent braucht nur einen kurzfristigen Kontext: das Repo oder einen Teil und zutreffende Hinweise. Vielleicht soll genau das ein Parameter des Kontrollers sein.“ | [Übergabe](../README.md#den-kontext-je-schritt-geben) je Rolle und Zustand |
| Förmliches Modell | „Keine versteckten Teile, die im Modell fehlen, aber nötig sind. Das Modell soll vielleicht unterscheiden: Ereignisse, Zustände und Aktionen.“ | Abläufe als [Zustandsdiagramm in TOML](vertiefung.de.md#ablaufregeln) |
| Halt als Teil der Maschine | „`ESCALATE` ist eine Aktion; danach diese Antwort: ein Ereignis? Braucht das nicht eine Formalisierung im Modell der Zustandsmaschine?“ | [Halt und `resume`](beispiele/halt-bei-widerspruch.de.md#5-entscheiden) |

Am 31.08. entschied er, Umsetzung und Review in der eigenen
Zustandsmaschine zu führen statt in Ralphex; am 01.09. lag die Grundlage
der eigenen Schleife im Repo
([`2d03da1`](https://github.com/blaumohn/ki-dev/commit/2d03da1)).

> „Wichtig ist die automatisierte Schleife: kein Lieferer-Mensch für Mitteilungen zwischen Kontroller- und Worker-Agenten. Das ist die Näherung erster Ordnung.“
>
> — blaumohn, 03.09.2026

## Beobachtung, Entscheidung, Commit

| Datum | Wortlaut | Im Repo |
|---|---|---|
| 03.09. | „Ein Vorgang soll nur enthalten, was man für die Umsetzung braucht.“ | Längengrenzen für die Felder eines Vorgangs ([PR an Beads](https://github.com/gastownhall/beads/pull/6902), Ende September) |
| 08.09. | „Eine Planungssitzung hat nach der Kompaktion kein vollständiges Transkript: 80 % der Planung sind Müll.“ | Vorgänge und Doku halten den Stand, die Historie liegt in Git; die [Abflachung](#offen) fehlt noch |
| 16.09. | „80 % der Tokens für fünf Stunden in einer halben Stunde: Das ist ein Token-Werfer. Kein Verhältnis zwischen Ergebnis und Verbrauch.“ | Grenzen für den Lauf, sechs Stunden später ([`0a89b28`](https://github.com/blaumohn/ki-dev/commit/0a89b28)); heute [Verbrauchsschutz](ausfuehrer.de.md#verbrauchsschutz) vor jedem Aufruf |
| 19.09. | „Agenten hören in solchen Fällen nicht von selbst auf, sondern versuchen nur weitere Wege: hoher Token-Verbrauch.“ | Ein Hindernis ist eine zulässige Antwort (`blocked`) und führt in den Halt |
| 22.09. | „Ist das nicht Overkill? Wer genau hat das bestellt?“ | Kriterien im Vorgang, Prüfer in eigener Sitzung, Tests als Tor vor `main` |
| 05.10. | Drei Ebenen: „Workflow-Ebene, Loop-Mechanik-Ebene, Agent-Adapter.“ | Erste Zustandstabelle eines Ablaufs in TOML, am selben Abend ([`9ee96b7`](https://github.com/blaumohn/ki-dev/commit/9ee96b7)) |
| 07.10. | „`ki-dev loop` ist ganz falsch: Seine Module müssen in Ausführer und Ablauf-Ebene getrennt werden. Das ist kein Wegwerfen des Quelltexts, sondern Umstrukturierung.“ | Ablauf, Ausführer und Adapter getrennt, sechs Stunden später ([`fde7647`](https://github.com/blaumohn/ki-dev/commit/fde7647)) |
| 07.10. | „Der Mensch ist genau ein Adapter.“ | Jede Rolle lässt sich von Hand oder mit vorgegebenen Antworten besetzen; so läuft [`make beispiel`](../README.md#2-beispiel-ohne-agenten) |
| 17.10. | „Man baut keinen Ablauf für eine bestimmte Aufgabe. Man baut Abläufe, um Arbeitsverfahren zu modellieren.“ | Das Beispielpaket [`implement_recheck`](../workflows/implement_recheck/implement_recheck.toml) kennt keine Aufgabe; Vorgang und Profil sind Eingaben |
| 27.10. | „ki-dev ist eine Ablauf-Fabrik, kein KI-Ablauf.“ | Beispiel als Aufgabenpaar: ein lösbarer und ein widersprüchlicher Auftrag ([`aa838a7`](https://github.com/blaumohn/ki-dev/commit/aa838a7)) |
| 12.11. | „ki-dev kann von einem Agenten verwendet werden, gleich wie von einem Menschen, um einen Ablauf zu verwalten.“ | Umbau in Gerüst und Ablaufpakete als Läufe von ki-dev ([Zählung](../README.md#ki-dev-an-sich-selbst)) |

## Warum nicht Gas City

Ende September, nach seinem PR an Beads, sah er sich
[Gas City](https://github.com/gastownhall/gascity) an und erwog zwei
Tage lang, ki-dev darauf aufzubauen oder den eigenen Ausführer
aufzugeben.

> „Gas City setzt schon um, was ich nur gesehen habe. Aber ich habe erkannt, dass es für mich mit zwei Basis-Konten keine V1 ist: Die Überwachung läuft in Echtzeit.“
>
> — blaumohn, 29.09.2026

> „Gas City lebt auf Beads; ki-dev orchestriert die Sitzungen direkt und synchron. ki-dev wird mit der geplanten Verbrauchsmessung den Token-Verbrauch der Agenten modellieren und kontrollieren.“
>
> — blaumohn, 30.09.2026

Er blieb bei ki-dev und nahm aus dem Vergleich die Schichten mit:

> „Der Vergleich mit Gas City zeigt genau das: Die echten Systemgrenzen sind dort, und wenn man das System kohärent baut, hat man ein stärkeres Programm.“
>
> — blaumohn, 05.10.2026

## Wer was gemacht hat

Stand 25.11.2026 (`070b847`). Die Commit-Zählungen beginnen am 27.08.2026 (UTC).

| Was | Zahl | Zählbefehl |
|---|---|---|
| Commits | 655 | `git rev-list --count --since=2026-08-27T00:00:00Z 070b847` |
| davon mit einem Claude-Modell als Mitautor | 322 | `git rev-list --count --since=2026-08-27T00:00:00Z --grep='^Co-Authored-By: Claude' 070b847` |

Davon stammen 210 Commits aus Läufen von ki-dev.

```bash
git log 070b847 --since=2026-08-27T00:00:00Z --format=%cs --extended-regexp \
  '--grep=^Generated-by: ki-dev( |$)' | wc -l
```

Mit `--since=2026-11-12T00:00:00Z` im selben Befehl ergeben sich 207
Commits. Diesen kürzeren Zeitraum verwendet die
[README-Tabelle](../README.md#ki-dev-an-sich-selbst).

Die versionierten Python-Dateien umfassen 30 993 Zeilen in `src/` und
55 607 Zeilen in `tests/`. Der Befehl gibt die Summen in dieser Reihenfolge aus.

```bash
for dir in src tests; do
  git ls-tree -r --name-only -z 070b847 -- "$dir" |
    while IFS= read -r -d '' path; do
      case "$path" in
        *.py) git show "070b847:$path" ;;
      esac
    done | wc -l
done
```

- **Mensch:** die Beobachtungen am Lauf und die Entscheidungen dieser
  Seite: Zustände, Schichten, Rollenrechte, Grenzen; dazu Vorgaben für
  Vorgänge und Doku und die Abnahme.
- **Agenten:** Code, Tests, Doku und der Zuschnitt der einzelnen
  Vorgänge; dazu Vorschläge, wenn er danach fragte. Die Prüffragen des
  Reviews etwa schlug am 02.11. ein Agent vor; er verlangte, dass sie
  feste Felder der Antwort werden.
- **Seit dem 12.11.** führt ein Verwalter-Agent die Läufe des Umbaus
  und nutzt ki-dev dabei über dieselben Befehle wie ein Mensch.

## Was schiefging

- **Verbrauch:** Der erste Lauf der Schleife verbrauchte am 16.09. das
  Kontingent von fünf Stunden zu 80 % in einer halben Stunde. Ursache
  und Grenzen stehen in
  [`0a89b28`](https://github.com/blaumohn/ki-dev/commit/0a89b28).
- **Bibliothek:** LangGraph ersetzte am 15.09. die erste
  Zustandsmaschine
  ([`7f1769b`](https://github.com/blaumohn/ki-dev/commit/7f1769b)) und
  wurde am 11.10. wieder entfernt
  ([`b79b834`](https://github.com/blaumohn/ki-dev/commit/b79b834)), als
  die Abläufe zu Daten wurden.
- **`PASS` mit Mängeln:** Am 02.11. ließ er einen Lauf nachprüfen, der
  mit grünen Tests und `PASS` nach `main` gegangen war. Es blieben drei
  Mängel
  ([`75bb1d5`](https://github.com/blaumohn/ki-dev/commit/75bb1d5)); am
  selben Tag kamen die Prüffragen dazu
  ([`7e394f9`](https://github.com/blaumohn/ki-dev/commit/7e394f9)).
- **Doku:** Texte von Agenten wuchsen mit jeder Ergänzung. Seit dem
  08.10. kommen die Befehle der README aus Skripten, die ein Test im
  leeren Container ausführt.

## Offen

- **Abflachung:** Aus einer langen Planungssitzung soll ein Stand ohne
  Verlauf werden. Der Ablauf dafür ist entworfen, aber nicht gebaut.

  > „Ich glaube, die Planungs-Abflachung ist der Schlüssel: Ohne sie verliert man einfach, was man gebaut hat, und braucht immer mehr Leistung für differenzielle Ergänzungen.“
  >
  > — blaumohn, 29.09.2026

- **Wirkung:** Ob ein Ablauf bessere Ergebnisse bringt als eine einzelne
  Sitzung, ist nicht gemessen ([Plan](wirksamkeitsmessung.de.md)).
