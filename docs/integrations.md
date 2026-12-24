# Integrações com OpenAI e Anthropic

Instale o extra `openai` ou `anthropic`. Em um checkout, passe `".[openai,anthropic]"`
ao `pip install` para instalar ambos. Os adaptadores usam OpenAI Python 2.x
e Anthropic Python 0.x a partir da versão 0.75. Passe um cliente oficial já
configurado e use um cofre por conversa. O aplicativo gerencia as credenciais
e o ciclo de vida do cliente.

O exemplo usa o SDK da OpenAI com uma resposta local. O corpo enviado ao
transporte contém o token e a resposta entregue ao aplicativo contém o valor
original.

```python
import json

import httpx
from openai import OpenAI

from velado import SessionVault
from velado.integrations.openai import VeladoOpenAI


def mock(request: httpx.Request) -> httpx.Response:
    assert json.loads(request.content)["messages"][0]["content"] == "CPF: <<CPF_1>>"
    return httpx.Response(
        200,
        json={
            "id": "completion",
            "object": "chat.completion",
            "created": 0,
            "model": "synthetic",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "Recebi <<CPF_1>>."},
                }
            ],
        },
    )


with httpx.Client(transport=httpx.MockTransport(mock)) as http:
    with OpenAI(api_key="mock" + "-credential", http_client=http) as sdk:
        client = VeladoOpenAI(sdk, SessionVault())
        result = client.chat.completions.create(
            model="synthetic",
            messages=[{"role": "user", "content": "CPF: 123.456.789-09"}],
        )
        assert result.choices[0].message.content == "Recebi 123.456.789-09."
```

O adaptador da Anthropic expõe `client.messages.create`. Este exemplo recebe
uma chamada de ferramenta e usa seu argumento restaurado para montar o
resultado local.

```python
import json

import httpx
from anthropic import Anthropic

from velado import SessionVault
from velado.integrations.anthropic import VeladoAnthropic


def mock(request: httpx.Request) -> httpx.Response:
    payload = json.loads(request.content)
    message = payload["messages"][-1]
    if message["content"] == "CPF: <<CPF_1>>":
        content = [
            {
                "type": "tool_use",
                "id": "call_1",
                "name": "lookup",
                "input": {"cpf": "<<CPF_1>>"},
            }
        ]
        stop_reason = "tool_use"
    else:
        [result] = message["content"]
        assert result["tool_use_id"] == "call_1"
        assert result["content"] == "CPF: <<CPF_1>>"
        content = [{"type": "text", "text": "Recebi <<CPF_1>>."}]
        stop_reason = "end_turn"
    return httpx.Response(
        200,
        json={
            "id": "message",
            "type": "message",
            "role": "assistant",
            "model": "synthetic",
            "content": content,
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": 3, "output_tokens": 4},
        },
    )


with httpx.Client(transport=httpx.MockTransport(mock)) as http:
    with Anthropic(api_key="mock" + "-credential", http_client=http) as sdk:
        client = VeladoAnthropic(sdk, SessionVault())
        options = {
            "model": "synthetic",
            "max_tokens": 64,
            "tools": [
                {
                    "name": "lookup",
                    "input_schema": {"type": "object", "properties": {"cpf": {"type": "string"}}},
                }
            ],
        }
        history = [{"role": "user", "content": "CPF: 123.456.789-09"}]
        [call] = client.messages.create(messages=history, **options).content
        assert call.type == "tool_use" and call.input == {"cpf": "123.456.789-09"}
        history.extend(
            [
                {"role": "assistant", "content": [call]},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": call.id,
                            "content": "CPF: " + call.input["cpf"],
                        }
                    ],
                },
            ]
        )
        [answer] = client.messages.create(messages=history, **options).content
        assert answer.type == "text" and answer.text == "Recebi 123.456.789-09."
```

Para clientes assíncronos, use `AsyncVeladoOpenAI` ou `AsyncVeladoAnthropic`
e aguarde `create`. Com `stream=True`, use `with` e `for` na versão síncrona ou
`async with` e `async for` na versão assíncrona. Os eventos mantêm os tipos
do SDK e podem ter deltas de texto vazios enquanto um alias está incompleto.
Cada chamada de ferramenta com argumentos JSON acumula até 1.048.576
caracteres. O argumento restaurado sai no final da escolha na OpenAI e
antes de `content_block_stop` na Anthropic. Os metadados da chamada, como
nome e identificador, chegam nos eventos do provedor.

## Dados estruturados

`pseudonymize_data` percorre um valor JSON já decodificado e devolve uma cópia
com os textos pseudonimizados. O nome do campo serve de rótulo para o detector,
então `João` é reconhecido em `nome` mesmo sem outro contexto. `restore_data`
faz o caminho inverso. Os adaptadores usam as mesmas funções em argumentos e
resultados JSON de ferramentas.

```python
from velado import SessionVault, pseudonymize_data, restore_data

vault = SessionVault()
record = {"nome": "João", "data_nascimento": "1990-02-01", "pedidos": [{"total": 10.5}]}
safe = pseudonymize_data(record, vault)
assert safe == {
    "nome": "<<NOME_1>>",
    "data_nascimento": "<<NASCIMENTO_2>>",
    "pedidos": [{"total": 10.5}],
}
assert restore_data(safe, vault) == record
```

São reconhecidos nomes de campo em `snake_case`, `camelCase` e com ou sem
acentos para pessoa (`nome`, `cliente`, `paciente`, `nome_mae`), CPF, CNPJ, CNH,
PIS, RENAVAM, CNS, RG, CEP, placa, telefone, idade, nascimento, endereço,
agência e conta. Itens de uma lista herdam o campo. O rótulo não dispensa as
regras do detector: `{"nome": "Zorbélia"}` continua sem detecção porque o nome
não está no vocabulário. Um campo como `idade_minima` também recebe o rótulo
`idade`. Chaves e números que parecem dados pessoais causam
`ValueError`, assim como valores fora dos tipos JSON.

## Limites

- A cobertura inclui texto de mensagens, o texto de sistema da Anthropic,
  o texto de resultados de ferramentas e valores de argumentos JSON de
  ferramentas. Um identificador precisa estar em um campo de texto
  reconhecível pelo detector. Dados distribuídos entre campos, imagens,
  áudio, documentos, URLs, citações, metadados e esquemas de ferramentas
  ficam fora da cobertura. Use a API de funções para preparar esses dados.
- Campos estruturais preservam nomes e IDs. Em conteúdo JSON processado,
  chaves e números que o detector reconhece como dados pessoais causam
  erro antes do envio. Para argumentos de entrada, use identificadores
  como strings JSON. Argumentos malformados gerados pelo modelo podem
  chegar ao aplicativo, que precisa validar qualquer chamada antes de
  executar uma ferramenta.
- Respostas restauradas contêm dados pessoais. O modelo pode induzir
  restauração ao reproduzir aliases da conversa. O cofre deve corresponder
  à mesma conversa e ao mesmo domínio de confiança. Os adaptadores cobrem
  `create`, incluindo `create(stream=True)`. Outros métodos, clientes
  beta e respostas brutas exigem integração explícita.
- Os adaptadores usam a estratégia padrão de tokens. Mantenha o histórico
  restaurado para enviá-lo novamente pelo adaptador. Entradas que já
  contêm um alias do cofre estão sujeitas às regras de colisão do núcleo.

Referências do protocolo. [OpenAI Chat Completions](https://developers.openai.com/api/reference/resources/chat),
[Anthropic Streaming](https://platform.claude.com/docs/en/build-with-claude/streaming)
e [Anthropic Tool Calls](https://platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls).
