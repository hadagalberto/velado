"""Optional extras must not allow versions with published security advisories."""

import re
import tomllib
from pathlib import Path

import pytest

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"

# Oldest release without a known advisory, from the PyPI JSON API
# ("vulnerabilities" field) and the linked GitHub advisories.
PATCHED = {
    # GHSA-79v4-65xg-pq4g and GHSA-537c-gmf6-5ccf: vulnerable OpenSSL statically
    # linked into the wheels used by AESGCM; GHSA-g6cj-pr64-35w5 fixed in 50.0.0.
    # https://github.com/pyca/cryptography/security/advisories
    "cryptography": (50, 0),
    # GHSA-mr82-8j83-vxmv (CVE-2024-3772): ReDoS in email validation before 2.4.0.
    # https://github.com/advisories/GHSA-mr82-8j83-vxmv
    "pydantic": (2, 4),
}


def _floors() -> list[tuple[str, str, tuple[int, ...]]]:
    extras = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"][
        "optional-dependencies"
    ]
    floors: list[tuple[str, str, tuple[int, ...]]] = []
    for extra, requirements in extras.items():
        for requirement in requirements:
            # PEP 508 name followed by a ">=" specifier with a release segment.
            # https://packaging.python.org/en/latest/specifications/dependency-specifiers/
            match = re.fullmatch(r"([A-Za-z0-9._-]+)>=([0-9]+(?:\.[0-9]+)*)(?:,.*)?", requirement)
            if match and match[1].lower() in PATCHED:
                version = tuple(int(part) for part in match[2].split("."))
                floors.append((extra, match[1].lower(), version))
    return floors


def test_every_advised_package_is_declared_with_a_floor() -> None:
    assert {name for _, name, _ in _floors()} == set(PATCHED)


@pytest.mark.parametrize(("extra", "name", "floor"), _floors())
def test_floor_excludes_vulnerable_releases(extra: str, name: str, floor: tuple[int, ...]) -> None:
    padded = floor + (0,) * (len(PATCHED[name]) - len(floor))
    assert padded >= PATCHED[name], f"{extra}: {name}>={floor} allows a vulnerable release"
