"""Blöcke in den DE/EN-Paaren von README und Beispielseite erzeugen.

Vorbild: lebenslauf-web-vorlage (scripts/gen-readme.py,
scripts/check-readme-en-sync.py).

Ein Skript ist ausführbar und zugleich Markdown: Zeilen, die mit ``#``
beginnen, werden Prosa (auch in einem HERE-Doc), die übrigen Zeilen
Code zwischen ``# ```bash`` und ``# ````. Codezeilen dürfen einen
Halbsatz als Zeilenend-Kommentar tragen (``  # …``); der
Befehlsvergleich DE/EN lässt ihn weg. Die deutschen Dokumente verwenden
readme-scripts/*.sh, die englischen readme-scripts/en/*.sh.
Skripte dürfen ohne Block bleiben. Bei Einbindung steht das Skript im
selben Dokumentpaar und genau einmal je Sprache:

    <!-- readme-script: readme-scripts/1-setup.sh -->
    …Prosa und bash-Block aus dem Skript…

    <p align="right"><sub>✓ Im leeren Container ausgeführt ·
    <a href="tests/…">Test</a></sub></p>  (eine Zeile)

    ```text
    …Ausgabeblock…
    ```
    …Prosa aus dem Skript…
    <!-- /readme-script -->

Ein Skript enthält genau einen bash-Block. Statuszeile und Ausgabe
folgen direkt diesem Block und kommen aus make readme-check (Format:
scripts/readme_results.py), für Skripte mit eingechecktem Ergebnis
eines echten Laufs (make readme-live, docs/beispiele/echtlauf/) aus
diesem; die Statuszeile verlinkt den Test des Skripts relativ zum
Dokumentort (tests/readme/test_<Name>.sh oder .py ab Repo-Wurzel).
Für die übrigen Skripte setzt --write DIR Status und Ausgabe aus DIR.
Ohne --write bleiben sie, wie sie im Dokument stehen. Ein neuer Block
beginnt mit „nicht ausgeführt“. Direkt nach dem bash-Block
darf das Skript selbst keinen text-Block haben.

Die Navigation erzeugt der Renderer aus den ##- und ###-Überschriften
nach dem Inhaltsblock:

    ## Inhalt

    <!-- readme-inhalt -->
    …Liste der Abschnitte, Unterabschnitte eingerückt…
    <!-- /readme-inhalt -->

Am Ende jedes späteren Abschnitts ohne Unterabschnitte, außer dem
letzten, steht ein rechtsbündiger Rücksprung „↑ Zum Inhalt“ zur
Überschrift über dem Block. Beides wird nicht von Hand gepflegt; ein
Dokument ohne Inhaltsblock bleibt unberührt.

Repo-Zitate (<!-- zitat: DATEI, Zeilen A-B --> … <!-- /zitat -->)
bleiben wörtlich; --check prüft auch die Quelle gegen den letzten
Commit des Zitatblocks. --refresh-quotes setzt sie bewusst neu ein.

Standard schreibt abweichende Dokumente; --check meldet sie ohne
zu schreiben. --staged prüft zusätzlich, dass ein gestagtes deutsches
Skript seine englische Entsprechung mitbringt (pre-commit). Exit 1 bei
Abweichung, fehlendem Skript, unvollständigem Inhaltsblock, fehlender
Übersetzung, Mehrfacheinbindung, abweichenden Befehlen zwischen
Deutsch und Englisch oder ungültigen Ergebnissen.

    .venv/bin/python scripts/render-readme.py [--check] [--staged]
        [--write DIR] [--refresh-quotes]
"""

from __future__ import annotations

import argparse
import itertools
import re
import sys
from pathlib import Path

from plumbum import local
from readme_docs import (
    BLOCK,
    DOCUMENTS,
    SCRIPT_DIRS,
    inclusion_problems,
    test_link,
    test_path,
)
from readme_results import (
    BASH_FENCE,
    FENCE_MARKER,
    LIVE_DIR,
    UnclosedFenceError,
    bash_close_index,
    excerpt,
    framed,
    load_results,
    rendered_status,
    result_status,
    text_block_after_bash,
    with_status,
)
from readme_zitate import sync_quotes

ROOT = Path(__file__).resolve().parents[1]
DE_DIR, EN_DIR = SCRIPT_DIRS["de"], SCRIPT_DIRS["en"]
STRIP_PREFIX = re.compile(r"^# ?")
LINE_COMMENT = re.compile(r"\s+# .*$")
TEST_LINK = re.compile(
    r' · (?:\[[Tt]est\]\([^)]*\)|<a href="[^"]*">[Tt]est</a>)$'
)
HEADING = re.compile(r"^(#{1,6}) +(.+?) *$")
NAV_LEVELS = (2, 3)
NUMBERED = re.compile(r"^(\d+)\. +(.+)$")
TOC_START, TOC_END = "<!-- readme-inhalt -->", "<!-- /readme-inhalt -->"
NAV = {
    "de": "↑ Zum Inhalt",
    "en": "↑ Back to contents",
}
# Rücksprung in der aktuellen und der früheren, handgeschriebenen Form.
NAV_LINE = re.compile(
    r'^(?:<p align="right"><a href="#[^"]+">↑ [^<]+</a></p>'
    r"|\[↑ [^\]]+\]\(#[^)]+\))$"
)


def main(argv: list[str]) -> int:
    args = parse_args(argv[1:])
    results = None
    if args.write is not None:
        results, problems = load_results(
            Path(args.write), section_names(DE_DIR)
        )
        if problems:
            return report(problems)
    live, problems = live_results()
    problems += inclusion_problems(ROOT)
    for scripts_dir in SCRIPT_DIRS.values():
        problems += output_slot_problems(scripts_dir)
    if problems:
        return report(problems)
    for document, language in DOCUMENTS.items():
        problems += sync_readme(
            document, language, args.check, results, live,
            args.refresh_quotes,
        )
    problems += filename_parity_problems() + command_parity_problems()
    if args.staged:
        problems += staged_change_symmetry_problems()
    return report(problems)


def live_results() -> tuple[dict[str, list[dict]], list[str]]:
    """Eingecheckte Ergebnisse eines Laufs mit echten Agenten."""
    if not (ROOT / LIVE_DIR).is_dir():
        return {}, []
    return load_results(ROOT / LIVE_DIR, section_names(DE_DIR))


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="render-readme.py")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--staged", action="store_true")
    parser.add_argument("--write", metavar="DIR")
    parser.add_argument(
        "--refresh-quotes", action="store_true",
        help="Repo-Zitate neu einsetzen und damit bestätigen",
    )
    args = parser.parse_args(argv)
    if args.check and args.refresh_quotes:
        parser.error("--check und --refresh-quotes schließen sich aus")
    return args


def report(problems: list[str]) -> int:
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


def sync_readme(
    document: str,
    language: str,
    check: bool,
    results: dict[str, list[dict]] | None,
    live: dict[str, list[dict]],
    refresh_quotes: bool = False,
) -> list[str]:
    text = (ROOT / document).read_text()
    quoted, problems = sync_quotes(ROOT, document, text, refresh_quotes)
    problems += missing_scripts(document, text)
    problems += toc_problems(document, text)
    if problems:
        return problems

    def render(match: re.Match[str]) -> str:
        try:
            return render_block(
                match, language, document, results, live, problems
            )
        except UnclosedFenceError as error:
            problems.append(f"{document}: {match.group(1)}: {error}")
            return match.group(0)

    rendered = BLOCK.sub(render, quoted)
    if problems:
        return problems
    rendered = with_navigation(rendered, language)
    if rendered == text:
        return []
    if check:
        return [
            f"{document}: weicht ab; "
            ".venv/bin/python scripts/render-readme.py ausführen"
        ]
    (ROOT / document).write_text(rendered)
    return []


def toc_problems(readme: str, text: str) -> list[str]:
    """Höchstens ein Inhaltsblock, vollständig und unter einer
    Überschrift."""
    lines = text.split("\n")
    starts, ends = lines.count(TOC_START), lines.count(TOC_END)
    if (starts, ends) == (0, 0):
        return []
    if (starts, ends) != (1, 1) or (
        lines.index(TOC_END) < lines.index(TOC_START)
    ):
        return [f"{readme}: Inhaltsblock unvollständig oder mehrfach"]
    if not any(
        index < lines.index(TOC_START)
        for index, _, _ in heading_lines(lines)
    ):
        return [f"{readme}: Inhaltsblock ohne Überschrift darüber"]
    return []


def missing_scripts(readme: str, text: str) -> list[str]:
    return [
        f"{readme}: Skript {script} fehlt"
        for script in BLOCK.findall(text)
        if not (ROOT / script).is_file()
    ]


def output_slot_problems(scripts_dir: Path) -> list[str]:
    problems = []
    for script in section_paths(scripts_dir):
        body = render_body((ROOT / script).read_text())
        if body.splitlines().count(BASH_FENCE) > 1:
            problems.append(
                f"{script}: mehrere bash-Blöcke; "
                "je Prüfabschnitt ein eigenes Skript verwenden"
            )
        try:
            text_block = text_block_after_bash(body)
        except UnclosedFenceError as error:
            problems.append(f"{script}: {error}")
            continue
        if text_block is not None:
            problems.append(
                f"{script}: text-Block direkt nach dem letzten "
                "bash-Block ist der Ausgabe aus make readme-check "
                "vorbehalten"
            )
    return problems


def render_block(
    match: re.Match[str],
    language: str,
    document: str,
    results: dict[str, list[dict]] | None,
    live: dict[str, list[dict]],
    problems: list[str],
) -> str:
    script = match.group(1)
    test = test_path(ROOT, script)
    below_output = Path(script).name in live
    if below_output:
        entries = live[Path(script).name]
        line = status_line(language, document, entries, test, live=True)
        output = excerpt(entries)
    elif results is None:
        line, output = kept_status(
            match.group(0), language, document, test
        )
    else:
        entries = results.get(Path(script).name)
        line = status_line(language, document, entries, test)
        output = excerpt(entries)
    body = render_body((ROOT / script).read_text())
    if bash_close_index(body.split("\n")) is None:
        problems.append(f"{script}: kein bash-Block")
        return match.group(0)
    body = with_status(body, line, output, below_output=below_output)
    return (
        f"<!-- readme-script: {script} -->\n{body}"
        "<!-- /readme-script -->"
    )


def with_navigation(text: str, language: str) -> str:
    """Inhaltsblock und Rücksprünge aus den Überschriften erzeugen;
    Form vorher von toc_problems geprüft."""
    lines = text.split("\n")
    if TOC_START not in lines:
        return text
    start, end = lines.index(TOC_START), lines.index(TOC_END)
    headings = heading_lines(lines)
    slugs = heading_slugs(headings)
    target = [
        slug
        for (index, _, _), slug in zip(headings, slugs, strict=True)
        if index < start
    ][-1]
    sections = [
        (index, level, title, slug)
        for (index, level, title), slug in zip(
            headings, slugs, strict=True
        )
        if index > end and level in NAV_LEVELS
    ]
    if not sections:
        return text
    entries = toc_entries(sections)
    label = NAV[language]
    nav = f'<p align="right"><a href="#{target}">{label}</a></p>'
    result = lines[: start + 1] + ["", *entries, "", TOC_END]
    result += lines[end + 1 : sections[0][0]]
    for position, (index, level, _, _) in enumerate(sections):
        last = position == len(sections) - 1
        end = len(lines) if last else sections[position + 1][0]
        body = without_nav(lines[index:end])
        if last:
            result += body
            continue
        while body[-1] == "":
            body.pop()
        leaf = sections[position + 1][1] <= level
        result += body + (["", nav, ""] if leaf else [""])
    return "\n".join(result)


def toc_entries(sections: list[tuple[int, int, str, str]]) -> list[str]:
    """Liste des Inhaltsblocks, Unterabschnitte eingerückt. Heißen alle
    Unterabschnitte eines Abschnitts „1. …“, „2. …“ fortlaufend ab 1,
    werden sie eine nummerierte Liste ohne die Nummer im Linktext."""
    entries: list[str] = []
    for level, run in itertools.groupby(sections, key=lambda s: s[1]):
        group = list(run)
        indent = "  " * (level - 2)
        numbers = [NUMBERED.match(title) for _, _, title, _ in group]
        ordered = level > 2 and all(numbers) and [
            int(match.group(1)) for match in numbers
        ] == list(range(1, len(group) + 1))
        pairs = zip(group, numbers, strict=True)
        for (_, _, title, slug), match in pairs:
            if ordered:
                number, text = match.groups()
                entries.append(f"{indent}{number}. [{text}](#{slug})")
            else:
                entries.append(f"{indent}- [{title}](#{slug})")
    return entries


def heading_lines(lines: list[str]) -> list[tuple[int, int, str]]:
    """(Zeilenindex, Ebene, Titel) jeder Überschrift außerhalb von
    Code-Blöcken."""
    headings = []
    fenced = False
    for index, line in enumerate(lines):
        if line.startswith(FENCE_MARKER):
            fenced = not fenced
        elif not fenced and (match := HEADING.match(line)):
            level, title = len(match.group(1)), match.group(2)
            headings.append((index, level, title))
    return headings


def heading_slugs(headings: list[tuple[int, int, str]]) -> list[str]:
    """Anker wie GitHub: Kleinschreibung, nur Buchstaben, Ziffern,
    Leerzeichen, - und _, Leerzeichen zu -; Wiederholung mit -1, -2."""
    slugs: list[str] = []
    seen: dict[str, int] = {}
    for _, _, title in headings:
        text = title.replace("`", "").strip().lower()
        text = "".join(
            ch for ch in text if ch.isalnum() or ch in " -_"
        ).replace(" ", "-")
        count = seen.get(text, 0)
        seen[text] = count + 1
        slugs.append(f"{text}-{count}" if count else text)
    return slugs


def without_nav(lines: list[str]) -> list[str]:
    """Zeilen ohne Rücksprünge, je mit der Leerzeile davor."""
    kept: list[str] = []
    for line in lines:
        if NAV_LINE.match(line):
            if kept and kept[-1] == "":
                kept.pop()
            continue
        kept.append(line)
    return kept


def status_line(
    language: str, document: str, entries: list[dict] | None,
    test: Path | None, *, live: bool = False,
) -> str:
    status = result_status(language, entries, live=live)
    return framed(status + test_link(language, document, test))


def kept_status(
    block: str, language: str, document: str, test: Path | None,
) -> tuple[str, list[str] | None]:
    """Status und Ausgabe erhalten, den Testlink aktualisieren."""
    text, output = rendered_status(block)
    if text is None:
        return status_line(language, document, None, test), output
    status = TEST_LINK.sub("", text)
    return framed(status + test_link(language, document, test)), output


def render_body(text: str) -> str:
    lines = text.splitlines()
    stripped = (STRIP_PREFIX.sub("", line) for line in lines)
    return "\n".join(stripped) + "\n"


def filename_parity_problems() -> list[str]:
    de_names = section_names(DE_DIR)
    en_names = section_names(EN_DIR)
    missing = (
        f"{DE_DIR / n} hat keine Entsprechung in {EN_DIR}/"
        for n in de_names - en_names
    )
    orphaned = (
        f"{EN_DIR / n} ist verwaist (keine Entsprechung in {DE_DIR}/)"
        for n in en_names - de_names
    )
    return sorted(missing) + sorted(orphaned)


def command_parity_problems() -> list[str]:
    pairs = (
        (de, EN_DIR / de.name)
        for de in section_paths(DE_DIR)
        if (ROOT / EN_DIR / de.name).is_file()
    )
    return [
        f"{de} und {en}: Befehle weichen voneinander ab"
        for de, en in pairs
        if extract_commands(de) != extract_commands(en)
    ]


def extract_commands(script: Path) -> list[str]:
    body = render_body((ROOT / script).read_text())
    return [
        LINE_COMMENT.sub("", line).rstrip()
        for block in fenced_blocks(body)
        for line in block.splitlines()
        if line.strip()
    ]


def fenced_blocks(body: str) -> list[str]:
    lines = body.splitlines()
    fence_lines = [
        i
        for i, line in enumerate(lines)
        if line.strip().startswith(FENCE_MARKER)
    ]
    # Ungerade Zahl von Zäunen ist ein Fehler im Skript, kein Grenzfall.
    pairs = zip(fence_lines[0::2], fence_lines[1::2], strict=True)
    return ["\n".join(lines[start + 1 : end]) for start, end in pairs]


def staged_change_symmetry_problems() -> list[str]:
    staged = set(staged_files())
    de_changed = (path for path in staged if is_de_section(path))
    return sorted(
        f"{path} geändert, aber {en_counterpart(path)} "
        "nicht mit committet"
        for path in de_changed
        if en_counterpart(path) not in staged
    )


def staged_files() -> list[str]:
    output = local["git"].run(
        args=["-C", ROOT, "diff", "--cached", "--name-only"],
        retcode=0,
        timeout=10,
    )[1]
    return output.splitlines()


def is_de_section(path: str) -> bool:
    return Path(path).parent == DE_DIR and path.endswith(".sh")


def en_counterpart(path: str) -> str:
    return (EN_DIR / Path(path).name).as_posix()


def section_paths(directory: Path) -> list[Path]:
    return sorted(
        path.relative_to(ROOT)
        for path in (ROOT / directory).glob("*.sh")
    )


def section_names(directory: Path) -> set[str]:
    return {path.name for path in section_paths(directory)}


if __name__ == "__main__":
    sys.exit(main(sys.argv))
