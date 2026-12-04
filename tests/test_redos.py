"""Exercise each library regex in an isolated interpreter with a safety deadline."""

import ast
import importlib
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

from velado import detect

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "velado"


def _regex_calls(tree: ast.AST) -> Iterator[tuple[str, ast.Call]]:
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "re"
            and node.func.attr != "escape"
        ):
            yield node.func.attr, node


def _modules() -> list[str]:
    # Discover modules from the complete production source, so adding a pattern
    # in a new detector cannot silently leave that module outside the bound.
    return [
        ".".join(source.relative_to(PACKAGE.parent).with_suffix("").parts)
        for source in sorted(PACKAGE.rglob("*.py"))
        if any(_regex_calls(ast.parse(source.read_text(encoding="utf-8"))))
    ]


def _patterns(module: ModuleType) -> set[re.Pattern[str]]:
    patterns: set[re.Pattern[str]] = set()
    for value in vars(module).values():
        if isinstance(value, re.Pattern):
            patterns.add(value)
        elif isinstance(value, dict):
            patterns.update(item for item in value.values() if isinstance(item, re.Pattern))
    source = module.__file__
    assert source is not None
    tree = ast.parse(Path(source).read_text(encoding="utf-8"))
    # All computed re.compile calls live at module scope, including the masks
    # dictionary. Inline re operations take literal patterns.
    compiled_count = sum(name == "compile" for name, _ in _regex_calls(tree))
    assert len(patterns) == compiled_count, "a compiled regex is missing from the inventory"
    for name, call in _regex_calls(tree):
        if name != "compile":
            expression = ast.literal_eval(call.args[0])
            flags = next(
                (ast.literal_eval(kw.value) for kw in call.keywords if kw.arg == "flags"), 0
            )
            patterns.add(re.compile(expression, flags))
    return patterns


def _attack_inputs() -> Iterator[str]:
    # Repeated prefixes exercise the restart cost. The suffixes either break a
    # word boundary or force a long candidate to fail near its end.
    yield "a" * 8_192 + "!"
    yield "9" * 8_192 + "X"
    yield " " * 8_192 + ":"
    yield ("9. " * 48 + "x;") * 45
    yield ("a " * 46 + "12345678901x;") * 45
    yield ('"' + r"\x" * 62 + "@example.invalid!") * 45
    yield ("a" * 64 + "@" + "x." * 126 + "@") * 24
    yield ("2001:" * 10 + "::g;") * 108
    yield ("rua " + "Brumas " * 8 + "1234567x;") * 108
    yield ("paciente: " + "a\u0301" * 41 + "-9;") * 108
    yield ("conta: " + "1. " * 20 + "X;") * 108


def _exercise(module: str) -> None:
    for pattern in _patterns(importlib.import_module(module)):
        for text in _attack_inputs():
            pattern.fullmatch(text)
            for _ in pattern.finditer(text):
                pass


@pytest.mark.parametrize("module", _modules())
def test_regexes_complete_on_bounded_hostile_inputs(module: str) -> None:
    # A runaway engine cannot hang pytest. Discard both streams to bound output
    # even on failure. This deadline is a safety fuse, separate from benchmarking.
    result = subprocess.run(
        [sys.executable, __file__, module],
        cwd=ROOT,
        timeout=15,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    assert result.returncode == 0, f"regex worker failed for {module}"


def test_detector_completes_bounded_hostile_scan() -> None:
    result = subprocess.run(
        [sys.executable, __file__, "detect"],
        cwd=ROOT,
        timeout=15,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    assert result.returncode == 0


if __name__ == "__main__":
    if sys.argv[1] == "detect":
        for text in _attack_inputs():
            detect(text)
    else:
        _exercise(sys.argv[1])
