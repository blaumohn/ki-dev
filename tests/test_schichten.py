"""Schichtrichtung: Ablauf → Ausführer → Adapter, nie rückwärts.

Geprüft wird die transitive Hülle der Importe im Quelltext (AST, auch
Importe innerhalb von Funktionen), nicht nur direkte Importe: ein
Umweg über ein Hilfsmodul ist ebenso eine Abhängigkeit.

- ``ki_dev.flow`` kennt weder Ausführer noch Adapter: Abläufe sind
  Daten, die nichts ausführen.
- ``ki_dev.adapter`` kennt weder Ausführer noch Ablauf: ein Adapter
  transportiert Eingabe und formale Ausgabe, mehr nicht.
- ``ki_dev.runner.cli`` ist der äußere CLI-Einstieg: er steckt
  Paket-Ops, Kontext, Katalog und Executoren zusammen. Nur dieses
  Modul darf diese Schichten importieren; die übrigen Runner-Module
  hängen nie von diesem Einstieg ab.
- ``ki_dev.handoff`` nutzt ``ki_dev.runner``. Der Ausführer selbst
  kennt die Übergabeanbindung nie. Sie lädt Katalog, Antwortdeutung
  und Eingaben der Übergaben als Paket-Ops über ``ops`` des Ablaufs
  (:mod:`ki_dev.handoff.package`) und importiert sie nie direkt.
- ``ki_dev.ops`` setzt deklarierte Operationen um (``checks``) und
  liefert Kontextquellen (``context``: Bead-Eingabe, Leitlinien,
  Grenzen, Beads-Leser); es kennt weder Ausführer noch Adapter noch
  Übergabeanbindung: eingesteckt wird es von außen.
- ``ki_dev.flow_ops`` setzt die Ablaufpakete zusammen (``ops`` eines
  Ablaufs): es nutzt Ausführer, Ops-Bausteine, Adapter und die
  Übergabeschnittstelle; keine andere Schicht und kein Kernmodul
  kennt es.
- Kernmodule außerhalb der Schichten (Deltas, Verbrauch, Nachweise)
  kennen weder Ausführer noch Übergabeanbindung noch Kommandozeile.
  Ein Modul, das nur eine Schicht nutzt, liegt in dieser Schicht.
- Kein Importzyklus, auch nicht über ``TYPE_CHECKING`` oder lokale
  Importe (die AST-Analyse sieht beide).
"""

from __future__ import annotations

import ast
from functools import cache
from importlib import import_module
from pathlib import Path

import pytest

SRC = Path(__file__).parent.parent / "src"
REMOVED_PACKAGE = ".".join(("ki_dev", "step"))


def _module_name(path: Path) -> str:
    parts = path.relative_to(SRC).with_suffix("").parts
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


MODULES = {
    _module_name(path): path for path in (SRC / "ki_dev").rglob("*.py")
}


def test_removed_package_has_no_source_or_references():
    path_name = REMOVED_PACKAGE.replace(".", "/")
    assert not (SRC / path_name).exists()
    old_names = (REMOVED_PACKAGE.encode(), path_name.encode())
    found = []
    for root in (SRC, SRC.parent / "tests"):
        for path in root.rglob("*"):
            if path.is_file() and "__pycache__" not in path.parts:
                content = path.read_bytes()
                if any(name in content for name in old_names):
                    found.append(path.relative_to(SRC.parent))
    assert sorted(found) == []


def test_removed_package_cannot_be_imported():
    with pytest.raises(ModuleNotFoundError) as error:
        import_module(REMOVED_PACKAGE)
    assert error.value.name == REMOVED_PACKAGE


@cache
def _direct(module: str) -> frozenset[str]:
    path = MODULES[module]
    package = (
        module
        if path.name == "__init__.py"
        else module.rpartition(".")[0]
    )
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                anchor = package.split(".")
                anchor = anchor[: len(anchor) - node.level + 1]
                base = ".".join([*anchor, base] if base else anchor)
            found.add(base)
            found.update(f"{base}.{alias.name}" for alias in node.names)
    return frozenset(name for name in found if name in MODULES)


def _closure(module: str) -> set[str]:
    seen: set[str] = set()
    pending = [module]
    while pending:
        current = pending.pop()
        for target in _direct(current) - seen:
            seen.add(target)
            pending.append(target)
    return seen


def _within(module: str, packages: str | tuple[str, ...]) -> bool:
    """Modul gehört zu einem der Pakete (``ki_dev.flow_ops`` gehört
    nicht zu ``ki_dev.flow``)."""
    if isinstance(packages, str):
        packages = (packages,)
    return any(
        module == package or module.startswith(f"{package}.")
        for package in packages
    )


def _layer(prefix: str) -> list[str]:
    return sorted(m for m in MODULES if _within(m, prefix))


@pytest.mark.parametrize(
    ("layer", "forbidden"),
    [
        ("ki_dev.flow", ("ki_dev.runner", "ki_dev.adapter")),
        ("ki_dev.adapter", ("ki_dev.runner", "ki_dev.flow")),
        (
            "ki_dev.runner",
            ("ki_dev.handoff", "ki_dev.ops", "ki_dev.flow_ops"),
        ),
        (
            "ki_dev.ops",
            (
                "ki_dev.runner", "ki_dev.adapter", "ki_dev.handoff",
                "ki_dev.flow_ops",
            ),
        ),
    ],
)
def test_layers_never_import_upwards(layer, forbidden):
    violations = {
        module: sorted(
            target
            for target in _closure(module)
            if _within(target, forbidden)
        )
        for module in _layer(layer)
        if module != "ki_dev.runner.cli"
    }
    assert {m: v for m, v in violations.items() if v} == {}


def test_no_module_is_named_after_a_loop():
    """Die Schleife ist eine Rückkante im Ablauf, kein Modul."""
    assert [m for m in MODULES if "loop" in m.rsplit(".", 1)[-1]] == []


_LAYERS = (
    "ki_dev.flow_ops",
    "ki_dev.runner",
    "ki_dev.handoff",
    "ki_dev.flow",
    "ki_dev.adapter",
    "ki_dev.beads_journal",
)
_TOP = {"ki_dev", "ki_dev.cli", "ki_dev.config_cli"}
_UPPER = (
    "ki_dev.flow_ops",
    "ki_dev.runner",
    "ki_dev.handoff",
    "ki_dev.cli",
    "ki_dev.config_cli",
)


def test_core_modules_never_import_runner_handoff_or_cli():
    core = [
        m
        for m in MODULES
        if not _within(m, _LAYERS) and m not in _TOP
    ]
    violations = {
        module: sorted(
            t for t in _closure(module) if _within(t, _UPPER)
        )
        for module in core
    }
    assert {m: v for m, v in violations.items() if v} == {}


def test_no_import_cycles():
    """Ein Modul erreicht sich über seine Importe nie selbst."""
    assert sorted(m for m in MODULES if m in _closure(m)) == []


def test_generic_package_runner_knows_no_roles_or_catalog():
    """Der generische Runner kennt Bindungen, keinen Fachkatalog."""
    forbidden = (
        "ki_dev.adapter",
        "ki_dev.flow_ops.implement.ops",
        "ki_dev.flow_ops.implement.machine",
        "ki_dev.flow_ops.implement.runtime",
    )
    assert not [
        m
        for m in _closure("ki_dev.runner.package")
        if _within(m, forbidden)
    ]


# --- Grenze Gerüst/Paket ----------------------------------------------

# Gerüstwörter, die auch als Rolle oder Zustandsart vorkommen: review
# ist Zustandsart des Review-Katalogs und Schlüssel der
# Leitlinienquelle; source und finished sind Zustände des gemeinsamen
# Katalogs.
_FRAMEWORK_WORDS = {"review", "source", "finished"}


def _package_words() -> set[str]:
    """Ablauf-, Phasen- und Rollennamen der mitgelieferten Pakete und
    ihre zusammengesetzten Zustandsnamen (``worker_step``,
    ``map.review``), aus den Abläufen selbst gelesen. Einfache
    Zustandswörter wie ``start`` oder ``error`` sind kein
    Paketwissen."""
    from ki_dev.flow.model import load_flow
    from ki_dev.flow.review_flow import review_flow_files

    words: set[str] = set(review_flow_files())
    for path in (SRC / "ki_dev" / "flow").glob("*.toml"):
        flow = load_flow(path.stem)
        words.add(flow.name)
        words |= {s for s in flow.states if "_" in s or "." in s}
        words |= {
            b.role for b in flow.bindings.values() if b.role is not None
        }
        words |= {
            op.role for state in flow.states.values()
            for op in state.operations if op.role is not None
        }
    return words - _FRAMEWORK_WORDS


def _literals(module: str) -> set[str]:
    """Zeichenketten im Code eines Moduls, ohne Docstrings."""
    path = SRC / Path(*module.split("."))
    if path.is_dir():
        path = path / "__init__.py"
    else:
        path = path.with_suffix(".py")
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(
            node,
            (
                ast.Module,
                ast.ClassDef,
                ast.FunctionDef,
                ast.AsyncFunctionDef,
            ),
        )
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docs
    }


@pytest.mark.parametrize(
    "layer", ["ki_dev.runner", "ki_dev.ops", "ki_dev.handoff"]
)
def test_framework_knows_no_package_names(layer):
    """Das Gerüst kennt keine Rollen- und Phasennamen; sie stehen nur
    als Daten in den Abläufen (Paket → Gerüst, nie umgekehrt)."""
    words = _package_words()
    found = {
        (module, value)
        for module in _layer(layer)
        for value in _literals(module)
        if value in words or value.partition(".")[0] in words
    }
    assert not found


def test_package_words_cover_phases_roles_and_flows():
    """Die Prüfung oben greift: Phasen, Rollen und Abläufe stehen in
    der Wortliste, Gerüstwörter nicht."""
    words = _package_words()
    assert {"map", "implement", "worker"} <= words
    assert {"implement.freeze", "map.review"} <= words
    assert not words & _FRAMEWORK_WORDS


# --- Übergaben ohne Musterwissen (ige.8) ------------------------------


def _pattern_words() -> set[str]:
    """Zustandsarten und Ereignisse der Muster im Gerüst-Katalog
    (``flow/patterns``), ohne Gerüstwörter."""
    import tomllib

    words: set[str] = set()
    for path in (SRC / "ki_dev" / "flow" / "patterns").glob("*.toml"):
        vocabulary = tomllib.loads(path.read_text(encoding="utf-8"))[
            "vocabulary"
        ]
        words |= {*vocabulary["kinds"], *vocabulary["events"]}
    return words - _FRAMEWORK_WORDS


def test_handoff_knows_no_pattern_vocabulary():
    """Zustandsarten (``correction``, ``machine``) und Ereignisse
    (``done``) eines Musters deuten seine Ops."""
    words = _pattern_words()
    found = {
        (module, value)
        for module in _layer("ki_dev.handoff")
        for value in _literals(module)
        if value in words
    }
    assert found == set()


def test_handoff_leaves_verdicts_and_checks_to_the_package():
    """Die Übergabeanbindung importiert Paket-Ops, Urteilsdeutung,
    Review-Ausgabe und Ausführung des Vorlaufs nicht direkt."""
    forbidden = (
        "ki_dev.flow_ops",
        "ki_dev.review_decision",
        "ki_dev.runner.review_output",
        "ki_dev.ops.checks.run",
    )
    found = {
        (module, target)
        for module in _layer("ki_dev.handoff")
        for target in _direct(module)
        if _within(target, forbidden)
    }
    assert found == set()


def test_pattern_words_cover_kinds_and_events():
    assert {"correction", "machine", "done", "PASS"} <= _pattern_words()


def test_package_cli_never_imports_legacy_implementation():
    assert not [
        m for m in _closure("ki_dev.runner.cli")
        if _within(m, "ki_dev.flow_ops.implement")
    ]


def test_guideline_selection_knows_no_role_or_phase_literals():
    forbidden = {"write", "review", "implement", "materialize", "map"}
    modules = (
        "ki_dev.handoff.boundary", "ki_dev.runner.turns",
        "ki_dev.ops.context.guidelines",
    )
    for module in modules:
        assert not _literals(module) & forbidden, module
