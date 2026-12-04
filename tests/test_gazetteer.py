import json
import socket
from importlib.resources import files

import pytest

from scripts import build_gazetteer
from velado import Entity, detect


def _ranking_page(kind: str, page: int) -> dict[str, object]:
    # Deliberate tied ranks. Pagination is by row index, including equal-frequency names.
    names = {
        ("nome", 1): ["Zorbelia", "Brumelia"],
        ("nome", 2): ["Teskelia", "Fanirela"],
        ("sobrenome", 1): ["Vaporal", "Nebral"],
    }
    return {
        "page": page,
        "showingFrom": page * 2 - 1,
        "showingTo": page * 2,
        "items": [{"nome": name, "rank": 1, "frequencia": 42} for name in names[kind, page]],
    }


def test_regeneration_sorts_aggregate_tokens_without_counts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(build_gazetteer, "RANK_LIMITS", {"nome": 4, "sobrenome": 2})
    monkeypatch.setattr(build_gazetteer, "PAGE_SIZE", 2)
    base = "https://servicodados.ibge.gov.br/api/v3/nomes/2022/localidade/0/ranking/"

    def get(url: str) -> bytes:
        assert url.startswith(base)
        kind, page = url.removeprefix(base).split("?page=")
        return json.dumps(_ranking_page(kind, int(page))).encode()

    rows = build_gazetteer.build(get).splitlines()
    assert rows[0].startswith("# IBGE, Censo Demográfico 2022")
    assert rows[1:] == [
        "nome\tbrumelia",
        "nome\tfanirela",
        "nome\tteskelia",
        "nome\tzorbelia",
        "sobrenome\tnebral",
        "sobrenome\tvaporal",
    ]


def test_gender_ranks_require_ten_to_one_evidence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(build_gazetteer, "GENDER_LIMIT", 3)
    monkeypatch.setattr(build_gazetteer, "PAGE_SIZE", 3)
    groups = {
        "F": [("Zorbelia", 2000), ("Fanirela", 500), ("Teskelia", 50)],
        "M": [("Nebral", 2000), ("Fanirela", 100), ("Teskelia", 50)],
    }

    def get(url: str) -> bytes:
        assert url.endswith("?page=1&sexo=" + url[-1])
        values = groups[url[-1]]
        return json.dumps(
            {
                "page": 1,
                "showingFrom": 1,
                "showingTo": 3,
                "items": [{"nome": name, "frequencia": count} for name, count in values],
            }
        ).encode()

    # An unlisted name's opposite count is at most the opposite cutoff.
    # The two overlapping names are 5:1 and 1:1, so neither gets a label.
    assert build_gazetteer.build_gender(get).splitlines()[1:] == ["F\tzorbelia", "M\tnebral"]


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"page": 2}, "Unexpected IBGE ranks"),
        ({"items": []}, "Unexpected IBGE ranks"),
        ({"items": [{"nome": "Inventalda", "frequencia": 1}] * 2}, "public aggregate"),
        ({"items": [{"nome": "Inventalda Nebral", "frequencia": 42}] * 2}, "name token"),
    ],
)
def test_regeneration_rejects_incomplete_pages_and_nonaggregate_rows(
    changes: dict[str, object], message: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(build_gazetteer, "RANK_LIMITS", {"nome": 2})
    monkeypatch.setattr(build_gazetteer, "PAGE_SIZE", 2)
    data = _ranking_page("nome", 1) | changes
    with pytest.raises(ValueError, match=message):
        build_gazetteer.build(lambda url: json.dumps(data).encode())


def test_shipped_gazetteer_is_compact_and_has_both_rankings() -> None:
    # Independently checked top tokens from IBGE's national ranking API.
    # https://servicodados.ibge.gov.br/api/v3/nomes/2022/localidade/0/ranking/nome
    # https://servicodados.ibge.gov.br/api/v3/nomes/2022/localidade/0/ranking/sobrenome
    resources = files("velado").joinpath("data")
    payload = resources.joinpath("ibge_names.tsv").read_bytes()
    assert len(payload) < 48_000 and b"\r" not in payload
    rows = payload.decode("utf-8").splitlines()[1:]
    assert rows == sorted(set(rows))
    assert sum(row.startswith("nome\t") for row in rows) == 1200
    assert sum(row.startswith("sobrenome\t") for row in rows) == 1500
    assert {"nome\tmaria", "nome\tjose", "sobrenome\tsilva", "sobrenome\tsantos"} <= set(rows)
    assert "Decree 8.777/2016" in resources.joinpath("ibge_names.LICENSE.txt").read_text("utf-8")


def test_packaged_gender_categories_use_official_aggregate_rankings() -> None:
    # IBGE groups these leading names by sex in its 2022 national ranking.
    # https://servicodados.ibge.gov.br/api/v3/nomes/2022/localidade/0/ranking/nome?sexo=F
    # https://servicodados.ibge.gov.br/api/v3/nomes/2022/localidade/0/ranking/nome?sexo=M
    payload = files("velado").joinpath("data", "ibge_given_name_gender.tsv").read_bytes()
    assert len(payload) < 4000 and b"\r" not in payload
    rows = payload.decode().splitlines()[1:]
    assert rows == sorted(set(rows))
    assert {"F\tana", "F\tmaria", "M\tjoao", "M\tjose"} <= set(rows)
    names = [row.split("\t")[1] for row in rows]
    assert len(set(names)) == len(names)


def test_name_detection_works_with_no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    from velado._names import _gazetteer

    def denied(*args: object, **kwargs: object) -> None:
        raise AssertionError("offline detection attempted network access")

    _gazetteer.cache_clear()
    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket, "getaddrinfo", denied)
    [finding] = detect("Nome: Ana da Cunha", entities=[Entity.NAME])
    assert finding.value == "Ana da Cunha"
