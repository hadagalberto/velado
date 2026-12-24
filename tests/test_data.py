"""Pseudonymise JSON-compatible data. Expected values are written by hand and synthetic."""

import json
from datetime import date
from typing import Any

import httpx
import openai
import pytest

from velado import Entity, NERMatch, SessionVault, pseudonymize_data, restore_data
from velado.integrations.openai import VeladoOpenAI

RECORD: dict[str, Any] = {
    "id": 7,
    "nomeCompleto": "João",
    "data_nascimento": "1990-02-01",
    "RG": "123456789",
    "idade": "35",
    "contatos": [{"telefone": "(11) 98765-4321", "principal": True}],
    "agencia": "1234",
    "conta_corrente": "56789",
    "endereco": "Alameda das Neblinas",
    "cpf_titular": "123.456.789-08",
    "observacao": None,
    "valor": 10.5,
}
TOKENS: dict[str, Any] = {
    "id": 7,
    "nomeCompleto": "<<NOME_1>>",
    "data_nascimento": "<<NASCIMENTO_2>>",
    "RG": "<<RG_3>>",
    "idade": "<<IDADE_4>>",
    "contatos": [{"telefone": "<<TELEFONE_5>>", "principal": True}],
    "agencia": "<<AGENCIA_6>>",
    "conta_corrente": "<<CONTA_7>>",
    "endereco": "<<ENDERECO_8>>",
    "cpf_titular": "<<CPF_9>>",
    "observacao": None,
    "valor": 10.5,
}


def test_field_names_give_context_and_the_record_round_trips() -> None:
    vault = SessionVault()
    before = json.dumps(RECORD)
    assert pseudonymize_data(RECORD, vault) == TOKENS
    assert json.dumps(RECORD) == before
    assert restore_data(TOKENS, vault) == RECORD


def test_list_items_inherit_the_field_and_other_fields_get_no_context() -> None:
    assert pseudonymize_data(
        {"clientes": ["Maria", "João"], "cor": "Rosa", "nome": "Plano Ouro", "cidade": "São Paulo"},
        SessionVault(),
    ) == {
        "clientes": ["<<NOME_1>>", "<<NOME_2>>"],
        "cor": "Rosa",
        "nome": "Plano Ouro",
        "cidade": "São Paulo",
    }


def test_options_reach_the_detector_with_original_offsets() -> None:
    class Model:
        detector_id = "model"

        def __call__(self, text: str, /) -> list[NERMatch]:
            assert text == "Oi, Zorbélia"
            return [NERMatch(4, 12, Entity.NAME, 1.0)]

    vault = SessionVault()
    assert pseudonymize_data({"nome": "Oi, Zorbélia"}, vault, ner=Model()) == {
        "nome": "Oi, <<NOME_1>>"
    }
    assert pseudonymize_data(
        {"idade": "42", "nome": "João"}, vault, default="redact", entities=[Entity.AGE]
    ) == {"idade": "[IDADE]", "nome": "João"}
    assert pseudonymize_data(
        {"idade": "42", "nome": "João"}, vault, default="redact", strategies={Entity.AGE: "mask"}
    ) == {"idade": "**", "nome": "[NOME]"}


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ({"cpf": 12345678909}, "numeric"),
        ({"ana@example.com": 1}, "object key"),
        ({1: "x"}, "keys must be strings"),
        ({"quando": date(2024, 1, 1)}, "JSON value"),
        ([float("nan")], "JSON value"),
    ],
)
def test_values_that_cannot_be_protected_are_rejected(value: Any, message: str) -> None:
    with pytest.raises(ValueError, match=message) as error:
        pseudonymize_data(value, SessionVault())
    assert "12345678909" not in str(error.value) and "ana@" not in str(error.value)


def test_tool_result_with_a_bare_first_name_reaches_the_provider_as_a_token() -> None:
    sent: list[Any] = []

    def provider(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(json.loads(request.content)["messages"][0]["content"]))
        return httpx.Response(
            200,
            json={
                "id": "completion",
                "object": "chat.completion",
                "created": 0,
                "model": "synthetic",
                "choices": [],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(provider)) as http:
        sdk = openai.OpenAI(api_key="mock" + "-credential", http_client=http)
        VeladoOpenAI(sdk, SessionVault()).chat.completions.create(
            model="synthetic",
            messages=[
                {
                    "role": "tool",
                    "tool_call_id": "call",
                    "content": '{"nome": "João", "data_nascimento": "1990-02-01T00:00:00Z"}',
                }
            ],
        )
    assert sent == [{"nome": "<<NOME_1>>", "data_nascimento": "<<NASCIMENTO_2>>T00:00:00Z"}]
