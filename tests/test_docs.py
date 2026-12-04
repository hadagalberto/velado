import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCUMENTS = sorted(ROOT.glob("README*.md")) + sorted((ROOT / "docs").rglob("*.md"))


@pytest.mark.parametrize("document", DOCUMENTS, ids=lambda path: str(path.relative_to(ROOT)))
def test_document_examples(document: Path) -> None:
    contents = document.read_text(encoding="utf-8")
    blocks = list(
        re.finditer(
            r"^(?P<fence>\x60{3,}|~{3,})(?P<language>[^\n]*)\n"
            r"(?P<snippet>.*?)^(?P=fence)[ \t]*$",
            contents,
            re.M | re.S,
        )
    )
    for block in blocks:
        language = block["language"].strip()
        assert language == "python", f"Add a test runner for {language!r} examples"
        exec(compile(block["snippet"], str(document), "exec"), {})
    assert blocks, f"Missing executable example in {document.name}"
