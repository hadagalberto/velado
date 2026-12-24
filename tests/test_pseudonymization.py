import hmac
import json
import re
from collections.abc import Sequence
from itertools import pairwise

import pytest
from hypothesis import given
from hypothesis import strategies as st

from velado import (
    CollisionError,
    Entity,
    NERMatch,
    SessionVault,
    Strategy,
    StreamingRestorer,
    pseudonymize,
    restore,
)

KEY = bytes(range(32))


def test_token_stability_exact_spelling_and_entity_override() -> None:
    vault = SessionVault()
    text = "CPF 123.456.789-09; Idade: 42; CPF 12345678909; CPF 123.456.789-09"
    entities = [Entity.CPF, Entity.AGE]
    expected = "CPF <<CPF_1>>; Idade: [IDADE]; CPF <<CPF_2>>; CPF <<CPF_1>>"
    assert (
        pseudonymize(text, vault, entities=entities, strategies={Entity.AGE: "redact"}) == expected
    )
    assert (
        pseudonymize(text, vault, entities=entities, strategies={Entity.AGE: "redact"}) == expected
    )
    assert restore(expected.lower(), vault) == (
        "cpf 123.456.789-09; idade: [idade]; cpf 12345678909; cpf 123.456.789-09"
    )
    assert restore("x<<cpf_1>><<CPF_2>>y; <<CPF_3>>; [CPF_1]", vault) == (
        "x123.456.789-0912345678909y; <<CPF_3>>; [CPF_1]"
    )


def test_mask_hash_and_redact_never_create_restore_entries() -> None:
    vault = SessionVault(key=KEY)
    text = "CPF 123.456.789-09"
    entities = [Entity.CPF]
    # RFC 4231 §4 describes HMAC-SHA-256 and truncation. Use the standard
    # library independently, with the documented serialization and 128-bit cut.
    # https://www.rfc-editor.org/rfc/rfc4231.html#section-4
    digest = hmac.digest(KEY, b"hash\0cpf\0" + b"12345678909", "sha256")[:16].hex()
    expected = f"CPF [CPF:{digest}]"
    for strategy, result in (
        (Strategy.MASK, "CPF ***.456.789-**"),
        (Strategy.HASH, expected),
        (Strategy.REDACT, "CPF [CPF]"),
    ):
        assert pseudonymize(text, vault, default=strategy, entities=entities) == result
        assert restore(result, vault) == result
    assert (
        pseudonymize("CPF 12345678909", vault, default=Strategy.HASH, entities=entities) == expected
    )
    assert (
        pseudonymize(
            text, SessionVault(key=bytes(reversed(KEY))), default=Strategy.HASH, entities=entities
        )
        != expected
    )
    assert pseudonymize("Idade: 42", vault, entities=[Entity.AGE], default="mask") == "Idade: **"


FORMATS = [
    (Entity.CPF, "CPF ", "123.456.789-08", r"\d{3}\.\d{3}\.\d{3}-\d{2}"),
    (
        Entity.CNPJ,
        "CNPJ ",
        "12.ABC.345/01DE-35",
        r"[\dA-Z]{2}\.[\dA-Z]{3}\.[\dA-Z]{3}/[\dA-Z]{4}-\d{2}",
    ),
    (Entity.CNPJ, "CNPJ ", "12.345.678/0001-95", r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}"),
    (Entity.CNH, "CNH ", "123456789-00", r"\d{9}-\d{2}"),
    (Entity.PIS, "PIS ", "123.45678.90-0", r"\d{3}\.\d{5}\.\d{2}-\d"),
    (Entity.TITULO_ELEITOR, "Título de eleitor ", "123456780106", r"\d{12}"),
    (Entity.RENAVAM, "RENAVAM ", "12345678-0", r"\d{8}-\d"),
    (Entity.CNS, "CNS ", "123456789010000", r"1\d{10}00[01]\d"),
    (Entity.CNS, "CNS ", "789123456789012", r"7\d{14}"),
    (Entity.CREDIT_CARD, "PAN ", "4111 1111 1111 1111", r"4\d{3}(?: \d{4}){3}"),
    (Entity.PIX_EVP, "", "12345678-1234-4234-8234-123456789abc", r"[a-f0-9-]{36}"),
    (Entity.CEP, "CEP ", "12345-678", r"\d{5}-\d{3}"),
    (Entity.PHONE, "Telefone ", "(21) 2345-6789", r"\+55 \(21\) 2\d{3}-\d{4}"),
    (Entity.PHONE, "Celular ", "+55 (11) 91234-5678", r"\+55 \(11\) 9\d{4}-\d{4}"),
    (Entity.EMAIL, "", "zz-synthetic@example.net", r"[a-z0-9]+@example\.invalid"),
    (Entity.IPV4, "", "192.0.2.42", r"192\.0\.2\.\d{1,3}"),
    (Entity.IPV6, "", "2001:db8::42", r"2001:db8:[0-9a-f:]+"),
    (Entity.PLATE, "Placa ", "ZZZ-1234", r"[A-Z]{3}-\d{4}"),
    (Entity.PLATE, "Placa ", "ZZZ1T23", r"[A-Z]{3}\d[A-Z]\d{2}"),
    (
        Entity.BOLETO,
        "Boleto ",
        "00190.00009 01234.567899 01234.567899 1 12340000001234",
        r"0019\d\.\d{5} \d{5}\.\d{6} \d{5}\.\d{6} \d \d{14}",
    ),
    (
        Entity.BOLETO,
        "Convênio ",
        "816000000000 000000000000 000000000000 000000000000",
        r"816\d{9}(?: \d{12}){3}",
    ),
    (
        Entity.BOLETO,
        "Convênio ",
        "818000000000 000000000000 000000000000 000000000000",
        r"818\d{9}(?: \d{12}){3}",
    ),
    (Entity.ADDRESS, "Endereço: ", "Rua Sintética, 987", r"Rua [A-Z][a-z]+, \d+"),
    (Entity.BIRTH_DATE, "Nascimento: ", "29/02/2000", r"\d{2}/\d{2}/\d{4}"),
    (Entity.BIRTH_DATE, "Nascimento: ", "2000-02-29", r"\d{4}-\d{2}-\d{2}"),
    (Entity.AGE, "Idade: ", "42", r"\d{2}"),
    (Entity.RG, "RG ", "SP-12.345.678-X", r"SP-\d{2}\.\d{3}\.\d{3}-X"),
    (Entity.BANK_AGENCY, "Agência ", "1234-X", r"\d{4}-X"),
    (Entity.BANK_ACCOUNT, "Conta: ", "12345678-0", r"\d{8}-\d"),
]


@pytest.mark.parametrize(("entity", "label", "original", "shape"), FORMATS)
def test_surrogate_shapes_and_exact_restoration(
    entity: Entity, label: str, original: str, shape: str
) -> None:
    vault = SessionVault(key=KEY)
    text = label + original
    options = [entity]
    rewritten = pseudonymize(text, vault, entities=options, default="surrogate")
    assert rewritten.startswith(label)
    assert rewritten != text
    assert re.fullmatch(shape, rewritten[len(label) :])
    assert (
        pseudonymize(text, SessionVault(key=KEY), entities=options, default="surrogate")
        == rewritten
    )
    assert restore(rewritten, vault) == text


def test_surrogates_have_valid_checksums_independent_of_detection() -> None:
    # Tesouro Nacional GRU §IV(a): the two examples below differ at a DV.
    # https://cdn.tesouro.gov.br/sistemas-internos/apex/producao/sistemas/thot/arquivos/publicacoes/31906_1049829/Protocolo_arrecadacao_GRU.pdf
    def cpf_valid(digits: str) -> bool:
        return all(
            (
                sum(int(d) * (position + 2) for position, d in enumerate(reversed(digits[:i])))
                * 10
                % 11
            )
            % 10
            == int(digits[i])
            for i in (9, 10)
        )

    assert cpf_valid("10000098744")
    assert not cpf_valid("10000098745")
    originals = ["100.000.987-44", "100.000.987-45", "123.456.789-09"]
    text = "; ".join("CPF " + value for value in originals + originals)
    vault = SessionVault(key=KEY)
    result = pseudonymize(text, vault, entities=[Entity.CPF], default="surrogate")
    aliases = re.findall(r"[0-9.]+-[0-9]{2}", result)
    assert len(aliases) == 6
    assert aliases[:3] == aliases[3:]
    assert len(set(aliases)) == 3 and set(aliases).isdisjoint(originals)
    assert all(cpf_valid(re.sub(r"\D", "", value)) for value in aliases)
    assert restore(result, vault) == text
    assert restore("CPF " + aliases[0].translate(str.maketrans("", "", ".-")), vault) == (
        "CPF " + originals[0]
    )


def test_name_gender_token_count_and_first_name_rewrite(monkeypatch: pytest.MonkeyPatch) -> None:
    from velado._surrogate import _name_pools

    _name_pools.cache_clear()
    monkeypatch.setattr(
        "velado._surrogate._gender_groups",
        lambda: (frozenset({"ana", "maria"}), frozenset({"joao", "jose"})),
    )
    vault = SessionVault(key=KEY)
    text = "Nome: Ana da Silva; Nome: Joao Santos"
    try:
        result = pseudonymize(text, vault, entities=[Entity.NAME], default="surrogate")
    finally:
        _name_pools.cache_clear()
    female, male = [part.removeprefix("Nome: ").split() for part in result.split("; ")]
    # IBGE national aggregates give the conventional names in each ranking.
    # https://www.ibge.gov.br/estatisticas/sociais/populacao/9552-censo-demografico-2022.html
    # With these independent two-name pools, the originals are excluded.
    assert female[0] == "Maria" and male[0] == "Jose"
    assert len(female) == 3 and female[1] == "da" and len(male) == 2
    assert restore(f"{female[0].upper()}, {male[0].lower()}!", vault) == "Ana, Joao!"
    assert (
        restore(f"{result.upper()}; x{male[0]}!", vault)
        == text.replace("Nome", "NOME") + f"; x{male[0]}!"
    )


def test_existing_alias_collision_is_atomic_and_literal_tokens_are_reserved() -> None:
    vault = SessionVault(key=KEY)
    assert pseudonymize("<<CPF_1>> CPF 123.456.789-09", vault, entities=[Entity.CPF]) == (
        "<<CPF_1>> CPF <<CPF_2>>"
    )
    with pytest.raises(CollisionError, match="already"):
        pseudonymize("CPF 100.000.987-44 and <<cpf_2>>", vault, entities=[Entity.CPF])
    assert pseudonymize("CPF 100.000.987-44", vault, entities=[Entity.CPF]) == "CPF <<CPF_3>>"
    assert restore("<<CPF_1>>", vault) == "<<CPF_1>>"


class WholeName:
    detector_id = "synthetic"

    def __call__(self, text: str) -> Sequence[NERMatch]:
        return [NERMatch(0, len(text), Entity.NAME, 1.0)]


def test_json_strings_escape_originals_without_rescanning() -> None:
    vault = SessionVault()
    original = 'X"\\\t\n<<NOME_1>>☃'
    assert pseudonymize(original, vault, entities=[Entity.NAME], ner=WholeName()) == "<<NOME_2>>"
    document = r'{"a":"<<nome_2>>","b":"\\\"<<NOME_2>>","c":"\u0041"}'
    # RFC 8259 §7 requires quotation marks, reverse solidus and controls to be escaped.
    # https://www.rfc-editor.org/rfc/rfc8259.html#section-7
    expected = {"a": original, "b": '\\"' + original, "c": "A"}
    assert json.loads(restore(document, vault)) == expected
    assert restore('"<<nome_2>>"', vault, json_strings=True) == json.dumps(original)
    assert restore("[info] <<nome_2>>", vault, json_strings=False) == "[info] " + original
    assert restore("[INFO] <<nome_2>>", vault) == "[INFO] " + original
    # Automatic mode escapes only what the section above requires, so accents stay readable.
    escaped = json.dumps(original, ensure_ascii=False)
    assert restore(' { "x": "<<nome_2>>" }', vault) == ' { "x": ' + escaped + " }"


@given(st.data(), st.sampled_from([False, True]))
def test_stream_chunking_matches_independent_expected_output(
    data: st.DataObject, as_json: bool
) -> None:
    vault = SessionVault(key=KEY)
    assert pseudonymize("Idade: 42", vault, entities=[Entity.AGE]) == "Idade: <<IDADE_1>>"
    phone = pseudonymize(
        "Telefone: (21) 2345-6789", vault, entities=[Entity.PHONE], default="surrogate"
    )
    number = re.sub(r"\D", "", phone)[2:]
    alias = number[:2] + "/" + number[2:6] + "." + number[6:]
    source = f"nunca <<idade_1; x<<idade_1>>y, {alias}! x{number}z <> <<IDADE_1>>."
    expected = f"nunca <<idade_1; x42y, (21) 2345-6789! x{number}z <> 42."
    if as_json:
        source, expected = json.dumps([source, r"\<<idade_1>>"]), json.dumps([expected, r"\42"])
    cuts = sorted(data.draw(st.lists(st.integers(0, len(source)), max_size=len(source))))
    for boundaries in ([0, *cuts, len(source)], list(range(len(source) + 1))):
        stream = StreamingRestorer(vault)
        parts = []
        for start, end in pairwise(boundaries):
            parts.append(stream.feed(source[start:end]))
            assert stream.buffered_characters <= len(phone.removeprefix("Telefone: "))
        parts.append(stream.finish())
        assert "".join(parts) == expected
    assert restore(source, vault) == expected


def test_stream_releases_unrelated_text_and_bounds_separator_runs() -> None:
    vault = SessionVault(key=KEY)
    assert pseudonymize("CPF 123.456.789-09", vault, entities=[Entity.CPF]) == "CPF <<CPF_1>>"
    stream = StreamingRestorer(vault)
    assert stream.feed("unrelated ") == "unrelated "
    assert stream.feed("<<cpf_") == ""
    assert stream.feed("1>>") == "123.456.789-09"
    assert stream.finish() == ""
    with pytest.raises(ValueError, match="finished"):
        stream.feed("")

    value = pseudonymize("CPF 100.000.987-44", vault, entities=[Entity.CPF], default="surrogate")[
        4:
    ]
    digits = re.sub(r"\D", "", value)
    stream = StreamingRestorer(vault)
    attack = digits[0] + "." * 40_000 + digits[1:]
    assert stream.feed(attack) + stream.finish() == attack


def test_surrogate_collision_with_original_in_same_input_is_reassigned() -> None:
    one = "CPF 123.456.789-09"
    options = [Entity.CPF]
    # Use the first proposal as an adversarial second original. The oracle is
    # the two originals and the requirement that both final aliases differ.
    first = pseudonymize(one, SessionVault(key=KEY), entities=options, default="surrogate")
    source = f"{one}; {first}"
    vault = SessionVault(key=KEY)
    result = pseudonymize(source, vault, entities=options, default="surrogate")
    aliases = result.split("; ")
    assert len(set(aliases)) == 2 and set(aliases).isdisjoint({one, first})
    assert restore(result, vault) == source

    # In an established session the alias cannot be reassigned. Zero-width
    # formatting still produces the same canonical CPF in the detector.
    established = SessionVault(key=KEY)
    pseudonymize(one, established, entities=options, default="surrogate")
    with pytest.raises(CollisionError, match="already"):
        pseudonymize(
            one + "; " + first.replace(".", ".\u200b", 1),
            established,
            entities=options,
            default="surrogate",
        )


def test_exhausted_age_domain_does_not_save_partial_mappings() -> None:
    vault = SessionVault(key=KEY)
    source = "CPF 123.456.789-09; " + "; ".join(f"Idade: {i}" for i in range(10))
    with pytest.raises(CollisionError, match="distinct IDADE"):
        pseudonymize(
            source, vault, entities=[Entity.AGE, Entity.CPF], strategies={Entity.AGE: "surrogate"}
        )
    assert restore("<<CPF_1>>", vault) == "<<CPF_1>>"
    assert pseudonymize("CPF 123.456.789-09", vault, entities=[Entity.CPF]) == "CPF <<CPF_1>>"


def test_alphanumeric_cnpj_avoids_collision_with_compact_source_spelling() -> None:
    original = "CNPJ 12.ABC.345/01DE-35"
    options = [Entity.CNPJ]
    proposal = pseudonymize(original, SessionVault(key=KEY), entities=options, default="surrogate")
    compact = re.sub(r"[^A-Z0-9]", "", proposal.removeprefix("CNPJ ")).lower()
    source = f"{original}; CNPJ {compact}"
    vault = SessionVault(key=KEY)
    result = pseudonymize(source, vault, entities=options, default="surrogate")
    aliases = [re.sub(r"[^A-Z0-9]", "", value[5:]).lower() for value in result.split("; ")]
    assert len(set(aliases)) == 2
    assert set(aliases).isdisjoint({"12abc34501de35", compact})
    assert restore(result, vault) == source
