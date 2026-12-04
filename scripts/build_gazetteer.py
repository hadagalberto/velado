"""Build the packaged lexicon from the national IBGE Censo 2022 rankings."""

import argparse
import json
from collections.abc import Callable
from pathlib import Path
from urllib.request import urlopen

BASE = "https://servicodados.ibge.gov.br/api/v3/nomes/2022/localidade/0/ranking"
DESTINATION = Path(__file__).resolve().parents[1] / "src/velado/data/ibge_names.tsv"
GENDER_DESTINATION = DESTINATION.with_name("ibge_given_name_gender.tsv")
RANK_LIMITS = {"nome": 1200, "sobrenome": 1500}
GENDER_LIMIT = 600
PAGE_SIZE = 30
MAX_RESPONSE_BYTES = 32768
HEADER = "# IBGE, Censo Demográfico 2022, Nomes no Brasil. See ibge_names.LICENSE.txt.\n"


def fetch(url: str) -> bytes:
    with urlopen(url, timeout=15) as response:
        content: bytes = response.read(MAX_RESPONSE_BYTES + 1)
    if len(content) > MAX_RESPONSE_BYTES:
        raise ValueError("IBGE ranking page exceeds the expected size")
    return content


def _ranking(get: Callable[[str], bytes], kind: str, limit: int, query: str = "") -> dict[str, int]:
    names: dict[str, int] = {}
    for page in range(1, limit // PAGE_SIZE + 1):
        payload = json.loads(get(f"{BASE}/{kind}?page={page}{query}"))
        items = payload["items"]
        start = (page - 1) * PAGE_SIZE + 1
        # IBGE assigns the same rank to equal counts, including across pages.
        if (
            payload["page"] != page
            or payload["showingFrom"] != start
            or payload["showingTo"] != start + PAGE_SIZE - 1
            or len(items) != PAGE_SIZE
        ):
            raise ValueError(f"Unexpected IBGE ranks on {kind} page {page}")
        for item in items:
            name, count = item["nome"], item["frequencia"]
            if not isinstance(count, int) or count < 20:
                raise ValueError("Expected a public aggregate frequency of at least 20")
            if not isinstance(name, str) or not name.isascii() or not name.isalpha():
                raise ValueError(f"Unexpected IBGE name token on {kind} page {page}")
            names[name.lower()] = count
    return names


def build(get: Callable[[str], bytes] = fetch) -> str:
    rows = [
        f"{kind}\t{name}\n"
        for kind, limit in RANK_LIMITS.items()
        for name in sorted(_ranking(get, kind, limit))
    ]
    return HEADER + "".join(rows)


def build_gender(get: Callable[[str], bytes] = fetch) -> str:
    rankings = {sex: _ranking(get, "nome", GENDER_LIMIT, f"&sexo={sex}") for sex in ("F", "M")}
    rows: list[str] = []
    for sex, other in (("F", "M"), ("M", "F")):
        opposite = rankings[other]
        cutoff = min(opposite.values())
        rows.extend(
            f"{sex}\t{name}\n"
            for name, count in sorted(rankings[sex].items())
            if count >= 10 * opposite.get(name, cutoff)
        )
    return HEADER + "".join(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare without writing")
    args = parser.parse_args()
    for destination, content in ((DESTINATION, build()), (GENDER_DESTINATION, build_gender())):
        encoded = content.encode("utf-8")
        if args.check:
            if destination.read_bytes() != encoded:
                parser.exit(1, f"IBGE rankings differ from {destination.name}.\n")
        else:
            destination.write_bytes(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
