"""Hilfen für Läufe, deren Review über die Inbox läuft: nur ein Bote
erhält Folgeschritte, die Übergabe liegt als Datei im Lauf."""

from pathlib import Path

from tests.test_runner_cli_resume import store


def review_via_inbox(path: Path) -> None:
    """Profil ändern: das Review antwortet nicht aus dem Mock, die
    Antwort kommt später per resume."""
    source = path.read_text().replace(
        '[review]\nexecutor = "mock"', '[review]\nexecutor = "inbox"'
    )
    begin = source.index("answers = ", source.index("[review]"))
    end = source.index("\n", begin)
    path.write_text(source[:begin] + source[end:])


def review_handoffs(tmp_path) -> list[str]:
    """Übergaben an das Review im Lauf, älteste zuerst."""
    directory = store(tmp_path).run_dir / "handoffs/turns"
    return [
        p.read_text() for p in sorted(directory.glob("*-review*.md"))
    ]
