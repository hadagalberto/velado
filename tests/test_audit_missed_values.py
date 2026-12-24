"""Detection regressions found in the 2026-12-24 audit.

Expected spans are written by hand. All values are synthetic: 123.456.789-09 is
the CPF vector of tests/test_detection.py and the names combine common IBGE
tokens.
"""

import pytest

from velado import Entity, SessionVault, detect, pseudonymize


def _found(text: str) -> list[tuple[Entity, str]]:
    return [(finding.entity, finding.value) for finding in detect(text)]


@pytest.mark.parametrize(
    ("text", "entity", "value"),
    [
        # Markdown and WhatsApp write emphasis as _text_ or __text__.
        ("_123.456.789-09_", Entity.CPF, "123.456.789-09"),
        ("__João Silva__ ligou", Entity.NAME, "João Silva"),
        ("_Idade: 42_", Entity.AGE, "42"),
        ("_(11) 98765-4321_", Entity.PHONE, "(11) 98765-4321"),
        ("_11987654321_", Entity.PHONE, "11987654321"),
        ("contato: _joao@example.com_", Entity.EMAIL, "joao@example.com"),
        ("_CEP 01310-100_", Entity.CEP, "01310-100"),
        # File names and form fields join words with underscores.
        ("anexo cpf_12345678909.pdf", Entity.CPF, "12345678909"),
        ("contrato_123.456.789-09_v2", Entity.CPF, "123.456.789-09"),
        ("joao_silva@example.com", Entity.EMAIL, "joao_silva@example.com"),
        ("_joao@example.com", Entity.EMAIL, "_joao@example.com"),
    ],
)
def test_underscore_does_not_hide_personal_data(text: str, entity: Entity, value: str) -> None:
    assert _found(text) == [(entity, value)]


@pytest.mark.parametrize(
    "text",
    ["IMG_20231224_123456.jpg", "order_12345678", "commit_abc1234", "lote_12345678900_a"],
)
def test_number_glued_to_an_identifier_needs_stronger_evidence(text: str) -> None:
    # 12345678900 has a wrong CPF check digit (the base gives 09).
    entities = [Entity.CPF, Entity.CEP, Entity.PHONE, Entity.PLATE, Entity.CNPJ]
    assert detect(text, entities=entities) == []


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("Meu e-mail é joao@example.com...", "joao@example.com"),
        ("joao@example.com- obrigado", "joao@example.com"),
        ("Escreva para ...joao@example.com", "joao@example.com"),
        ("e-mail...joao@example.com", "joao@example.com"),
    ],
)
def test_email_next_to_ellipsis_or_dash(text: str, value: str) -> None:
    assert _found(text) == [(Entity.EMAIL, value)]


def test_ip_addresses_before_an_ellipsis() -> None:
    # RFC 5737 and RFC 3849 documentation ranges.
    assert _found("IP 192.0.2.42... e 2001:db8::42...") == [
        (Entity.IPV4, "192.0.2.42"),
        (Entity.IPV6, "2001:db8::42"),
    ]


@pytest.mark.parametrize(
    ("text", "values"),
    [
        ("Cliente—João Silva", ["João Silva"]),
        ("João Silva—CPF pendente", ["João Silva"]),
        ("João Silva\u2013Maria Souza", ["João Silva", "Maria Souza"]),
        ("-João Silva\n-Maria Souza", ["João Silva", "Maria Souza"]),
        ("1-João Silva 2-Maria Souza", ["João Silva", "Maria Souza"]),
        ("João Silva-Souza ligou", ["João Silva-Souza"]),
        ("Ana-Maria Silva ligou", ["Ana-Maria Silva"]),
        ("Meu nome é João.", ["João"]),
        ("Oi, me chamo Maria, tudo bem?", ["Maria"]),
    ],
)
def test_names_next_to_dashes_and_introductions(text: str, values: list[str]) -> None:
    assert [f.value for f in detect(text, entities=[Entity.NAME])] == values


@pytest.mark.parametrize(
    ("text", "value", "canonical"),
    [
        # Anatel: the national trunk prefix 0 precedes the two-digit area code.
        ("Tel (011) 98765-4321", "(011) 98765-4321", "+5511987654321"),
        ("+55 (011) 98765-4321", "+55 (011) 98765-4321", "+5511987654321"),
        ("tel 011 98765 4321", "011 98765 4321", "+5511987654321"),
        ("tel: 011 2345-6789", "011 2345-6789", "+551123456789"),
        ("(11) 98765-4321/4322", "(11) 98765-4321", "+5511987654321"),
        ("Fone(11)98765-4321", "(11)98765-4321", "+5511987654321"),
        ("tel11987654321", "11987654321", "+5511987654321"),
    ],
)
def test_phone_with_trunk_prefix_extension_or_glued_label(
    text: str, value: str, canonical: str
) -> None:
    assert [(f.entity, f.value, f.normalized) for f in detect(text)] == [
        (Entity.PHONE, value, canonical)
    ]


@pytest.mark.parametrize(
    ("text", "values"),
    [
        (
            "CPF/CNPJ: 123.456.789-09/12.345.678/0001-95",
            ["123.456.789-09", "12.345.678/0001-95"],
        ),
        ("cel. 11987654321/11987654322", ["11987654321", "11987654322"]),
        ("12345678909/11987654321", ["12345678909", "11987654321"]),
    ],
)
def test_values_separated_by_a_slash(text: str, values: list[str]) -> None:
    assert [f.value for f in detect(text)] == values


@pytest.mark.parametrize("text", ["Processo 01310100/2024", "Ofício 123456789/2024", "1/01310100"])
def test_a_number_and_a_year_are_not_two_values(text: str) -> None:
    entities = [Entity.CEP, Entity.CPF, Entity.CNPJ, Entity.PHONE]
    assert detect(text, entities=entities) == []


def test_label_glued_to_an_identifier() -> None:
    assert _found("CPF12345678909, cnpj12.345.678/0001-95") == [
        (Entity.CPF, "12345678909"),
        (Entity.CNPJ, "12.345.678/0001-95"),
    ]


def test_entity_filter_rejects_unknown_names_instead_of_finding_nothing() -> None:
    text = "CPF 123.456.789-09"
    for wrong in (["CPF"], "cpf", Entity.CPF):
        with pytest.raises(ValueError):
            detect(text, entities=wrong)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            pseudonymize(text, SessionVault(), entities=wrong)  # type: ignore[arg-type]
    assert detect(text, entities=["cpf"]) == detect(text)  # type: ignore[list-item]


@pytest.mark.parametrize(
    ("text", "values"),
    [
        ("IP...2001:db8::1", ["2001:db8::1"]),
        ("2001:db8::1...ok", ["2001:db8::1"]),
        ("2001:db8::1...123.456.789-09", ["2001:db8::1", "123.456.789-09"]),
        ("joao@example.com...123", ["joao@example.com"]),
        ("joao@example.com...Maria", ["joao@example.com"]),
    ],
)
def test_ellipsis_between_a_value_and_a_word(text: str, values: list[str]) -> None:
    assert [f.value for f in detect(text)] == values


def test_card_next_to_a_slash_and_a_number() -> None:
    # 4111 1111 1111 1111 is the usual test number: Luhn sum 30.
    text = "4111 1111 1111 1111/123.456.789-09"
    assert [f.value for f in detect(text)] == ["4111 1111 1111 1111", "123.456.789-09"]
