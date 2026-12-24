"""False positives found in the 2026-12-24 audit.

Expected spans are written by hand. Every value is synthetic.
"""

import pytest

from velado import Entity, SessionVault, detect, pseudonymize


def _found(text: str) -> list[tuple[Entity, str]]:
    return [(finding.entity, finding.value) for finding in detect(text)]


@pytest.mark.parametrize(
    "text",
    [
        "Pagamento de dez 2023 e jan/2024, ref. MAR-2024.",
        "O contrato dos 2024 itens cita a Lei 8080.",
        "Certificado ISO 9001 conforme a NBR 6023 e a RFC 8259.",
        "Resultado melhor que o de 2023 e a de 2022.",
        "Ligue no telefone novo 42 vezes em dezembro 2023.",
        "A turma tem 35 alunos e 12 professores.",
        "Paguei via Pix 500 reais e enviei via Sedex 10.",
        "Comprei uma TV Samsung 50 polegadas.",
        "https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm",
        "https://dl.acm.org/doi/pdf/10.1145/42372.42381",
    ],
)
def test_ordinary_prose_is_not_a_plate_a_cnpj_or_an_address(text: str) -> None:
    assert _found(text) == []
    assert pseudonymize(text, SessionVault()) == text


@pytest.mark.parametrize(
    ("text", "entity", "value"),
    [
        ("Vi o carro abc 1234 parado", Entity.PLATE, "abc 1234"),
        ("Placa: DEZ 2023", Entity.PLATE, "DEZ 2023"),
        ("Placa JAN-2024", Entity.PLATE, "JAN-2024"),
        ("CNPJ: telefone novo 42", Entity.CNPJ, "telefone novo 42"),
        ("12.ABC.345/01DE-45", Entity.CNPJ, "12.ABC.345/01DE-45"),
        ("12 ABC 345 01DE 45", Entity.CNPJ, "12 ABC 345 01DE 45"),
        ("Via Anchieta, km 12", Entity.ADDRESS, "Via Anchieta, km 12"),
        ("Endereço: via das Brumas, 12", Entity.ADDRESS, "via das Brumas, 12"),
        ("Tv. das Brumas, 12", Entity.ADDRESS, "Tv. das Brumas, 12"),
    ],
)
def test_labels_and_conventional_formats_still_win(text: str, entity: Entity, value: str) -> None:
    assert _found(text) == [(entity, value)]
