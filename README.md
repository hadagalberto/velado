# velado

Biblioteca Python e CLI para detectar dados pessoais brasileiros em texto,
substituir os valores encontrados antes de enviar o texto a um LLM e restaurar
pseudônimos na resposta, inclusive em streaming.

## Instalação

Use Python 3.11 a 3.14. Com Git no `PATH` e acesso ao repositório, instale
diretamente do código-fonte no ambiente Python escolhido.

~~~sh
python -m pip install "velado @ git+https://github.com/hadagalberto/velado.git"
~~~

Se você já tem uma cópia local, execute a partir da raiz do repositório.

~~~sh
python -m pip install .
~~~

Para fixar a versão em uma instalação via Git, acrescente `@` e o SHA completo
do commit ao final da URL. O projeto é distribuído pelo repositório Git.
Os extras `crypto`, `openai`, `anthropic` e `spacy` são opcionais. [Sintaxe do pip](https://pip.pypa.io/en/stable/topics/vcs-support/#git).

## Detectar e restaurar

```python
from velado import Entity, detect

# CPF de exemplo do ENEM 2009, questão 158 (caderno cinza).
# https://download.inep.gov.br/educacao_basica/enem/provas/2009/dia2_caderno6_cinza.pdf#page=26
text = "O documento de exemplo é 123.456.789-09."
[finding] = detect(text, entities=[Entity.CPF], report_invalid=False)
assert finding.normalized == "12345678909"
assert text[finding.start : finding.end] == "123.456.789-09"
```

Consulte os [formatos, níveis de confiança e limitações](docs/detectors.md).
O comando `velado scan - --format json` lê texto UTF-8 da entrada padrão e
lista os dados encontrados. Para ler um arquivo, passe seu caminho no lugar de `-`.

Use um cofre por sessão para restaurar dados na resposta do modelo.

```python
from velado import SessionVault, pseudonymize, restore

vault = SessionVault()
prompt = pseudonymize("CPF 123.456.789-09", vault)
assert prompt == "CPF <<CPF_1>>"
# Resposta simulada. O mesmo cofre recupera a grafia original.
answer = restore("Documento: <<cpf_1>>.", vault)
assert answer == "Documento: 123.456.789-09."
vault.destroy()
```

Para registros JSON, `pseudonymize_data` usa o nome dos campos como contexto e
`restore_data` desfaz a troca. Veja [dados estruturados](docs/integrations.md#dados-estruturados).

## Documentação

- Estratégias por entidade, cofre criptografado e CLI em lote. [Estratégias](docs/strategies.md).
- Restauração incremental e strings JSON. [Streaming](docs/streaming.md).
- OpenAI Chat Completions e Anthropic Messages. [Integrações](docs/integrations.md).
- Precisão, revocação e F1 no corpus sintético. [Avaliação](docs/evaluation.md).
- Pseudonimização, risco de reidentificação e limites legais. [LGPD](docs/lgpd.md).
- [Contribuições](CONTRIBUTING.md), [histórico de mudanças](CHANGELOG.md) e [licença](LICENSE).

[Read the English README](README.en.md).
