import json
import os
import re
import shlex
import subprocess
import sys
from importlib.metadata import Distribution
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GIT_URL = "https://github.com/hadagalberto/velado.git"
DOCUMENTS = sorted(ROOT.glob("README*.md")) + sorted((ROOT / "docs").rglob("*.md"))


def _check_install(snippet: str, target: Path) -> None:
    command = shlex.split(snippet)
    # pip VCS Support specifies the direct URL syntax and supports both HTTPS
    # and file URLs: https://pip.pypa.io/en/stable/topics/vcs-support/#git
    assert command[:4] == ["python", "-m", "pip", "install"]
    assert len(command) == 5
    requirement = command[4]
    assert requirement in {".", f"velado @ git+{GIT_URL}"}

    # Use the real pip/Git command with an offline remote for repeatable CI.
    # Git's url.<base>.insteadOf preserves the original URL in pip metadata.
    # https://git-scm.com/docs/git-config#Documentation/git-config.txt-urlltbasegtinsteadOf
    env = {name: value for name, value in os.environ.items() if not name.startswith("PIP_")}
    env.update(
        PIP_CONFIG_FILE=os.devnull,
        PIP_DISABLE_PIP_VERSION_CHECK="1",
        PIP_NO_CACHE_DIR="1",
        PIP_NO_INDEX="1",
        PIP_TARGET=str(target),
        GIT_ALLOW_PROTOCOL="file",
        GIT_CONFIG_COUNT="1",
        GIT_CONFIG_KEY_0=f"url.{ROOT.as_uri()}.insteadOf",
        GIT_CONFIG_VALUE_0=GIT_URL,
    )
    completed = subprocess.run(
        [sys.executable, *command[1:], "--no-build-isolation"],
        cwd=ROOT,
        env=env,
        timeout=60,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    assert completed.returncode == 0, f"Documented install failed: {snippet.strip()}"

    # PEP 610 records the installation origin alongside the installed files.
    # https://peps.python.org/pep-0610/#specification
    [dist] = Distribution.discover(name="velado", path=[str(target)])
    assert dist.metadata["Name"] == "velado"
    assert {entry.name for entry in dist.entry_points if entry.group == "console_scripts"} == {
        "velado",
    }
    assert (target / "velado" / "data" / "ibge_names.tsv").is_file()
    metadata = dist.read_text("direct_url.json")
    assert metadata is not None
    direct_url = json.loads(metadata)
    if requirement == ".":
        assert direct_url["url"] == ROOT.as_uri()
        assert "dir_info" in direct_url
    else:
        assert direct_url["url"] == GIT_URL
        assert direct_url["vcs_info"]["vcs"] == "git"


@pytest.mark.parametrize("document", DOCUMENTS, ids=lambda path: str(path.relative_to(ROOT)))
def test_document_examples(document: Path, tmp_path: Path) -> None:
    contents = document.read_text(encoding="utf-8")
    blocks = list(
        re.finditer(
            r"^(?P<fence>\x60{3,}|~{3,})(?P<language>[^\n]*)\n"
            r"(?P<snippet>.*?)^(?P=fence)[ \t]*$",
            contents,
            re.M | re.S,
        )
    )
    for index, block in enumerate(blocks):
        language = block["language"].strip()
        if language == "sh":
            _check_install(block["snippet"], tmp_path / f"install-{index}")
        else:
            assert language == "python", f"Add a test runner for {language!r} examples"
            exec(compile(block["snippet"], str(document), "exec"), {})
    assert blocks, f"Missing executable example in {document.name}"
