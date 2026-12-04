"""Regression tests for name spans found in the 2026-12 review.

All names are synthetic combinations. "Zorbelião" and "Fanirela" are
invented tokens that are absent from the IBGE rankings, standing in for rare
or foreign surnames that a finite gazetteer cannot list.
"""

import pytest

from velado import Entity, SessionVault, detect, pseudonymize


@pytest.mark.parametrize(
    ("prefix", "value", "suffix"),
    [
        # A person cue already establishes the name; a capitalised word that the
        # gazetteer lacks must not be sent to the model in clear.
        ("Cliente: ", "João Zorbelião da Silva", ", CPF pendente."),
        ("Paciente: ", "Ana Paula Fanirela", "; retorno em 7 dias."),
        ("Nome completo: ", "MARIA ZORBELIÃO", "."),
        # Without a cue the name needs a known surname first, as before. A
        # trailing unknown capitalised surname now stays inside the span.
        ("Reunião com ", "Maria das Graças Zorbelião", " amanhã."),
        # "Leão" is a surname in the IBGE ranking and ambiguous as a word, so it
        # is accepted only with an explicit person cue.
        ("Responsável: ", "Leão", "."),
        ("Paciente: ", "Leão Andrade", "."),
        # A field label or a title before an unknown capitalised token.
        ("Nome: ", "Zorbelião Andrade", "."),
        ("Dra. ", "Fanirela Souza", " assinou."),
    ],
)
def test_cued_and_extended_names_cover_unknown_tokens(prefix: str, value: str, suffix: str) -> None:
    text = prefix + value + suffix
    findings = [f for f in detect(text) if f.entity is Entity.NAME]
    assert [(f.start, f.end) for f in findings] == [(len(prefix), len(prefix + value))]


@pytest.mark.parametrize(
    "text",
    [
        "Cliente: Banco Zorbelião.",
        "Cliente Premium Zorbelião ativo.",
        "Paciente: estável, sem queixas.",
        "Cidade: Zorbelião; Empresa: Fanirela.",
        "A cor é Rosa. A Luz apagou. Leão é o mascote.",
        "Maria da Silva Ltda emitiu nota.",
    ],
)
def test_unknown_tokens_still_need_person_evidence(text: str) -> None:
    assert [f.value for f in detect(text, entities=[Entity.NAME])] == []


def test_unknown_surname_is_not_left_in_clear_after_pseudonymisation() -> None:
    vault = SessionVault(key=bytes(32))
    result = pseudonymize("Cliente: João Zorbelião da Silva.", vault, entities=[Entity.NAME])
    assert result == "Cliente: <<NOME_1>>."


@pytest.mark.parametrize(
    ("text", "name"),
    [
        # One field per line: normalisation reads the line break as a space, so
        # the next label must still end the name.
        ("Nome: João Silva\nCPF: 123.456.789-09", "João Silva"),
        ("Paciente: Ana Lima\nEndereço: Rua das Brumas, 12", "Ana Lima"),
        ("Nome: Ana Lima\nE-mail: teste@example.com", "Ana Lima"),
        ("Cliente: Paulo Souza RG 12.345.678-X", "Paulo Souza"),
        ("Cliente: Ana Lima CPF 123.456.789-09", "Ana Lima"),
        ("Maria Silva Telefone 11", "Maria Silva"),
    ],
)
def test_name_span_stops_before_the_next_field_label(text: str, name: str) -> None:
    assert [f.value for f in detect(text, entities=[Entity.NAME])] == [name]


@pytest.mark.parametrize(
    "text",
    [
        "Nome: Plano Ouro.",
        "Responsável: Setor Financeiro.",
        "Paciente: Estável.",
        "Nome: Zorbelião Fanirela.",
    ],
)
def test_unlisted_tokens_alone_are_not_a_name(text: str) -> None:
    # A field label or title admits an unlisted first token only when the span
    # also contains an IBGE first name or surname.
    assert detect(text, entities=[Entity.NAME]) == []
