# velado

Biblioteca Python para detectar e pseudonimizar dados pessoais brasileiros em texto. A instalação a partir
de um checkout requer Python 3.11 ou superior. No ambiente Python escolhido, execute
`python -m pip install .` a partir da raiz do repositório.

```python
from velado import Entity, detect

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
assert pseudonymize("CPF 123.456.789-09", vault) == "CPF <<CPF_1>>"
assert restore("Documento: <<cpf_1>>.", vault) == "Documento: 123.456.789-09."
vault.destroy()
```

Veja as [estratégias, o cofre criptografado e o uso da CLI](docs/strategies.md) e a
[restauração em streaming](docs/streaming.md).

Os [adaptadores de SDK](docs/integrations.md) integram o cofre ao OpenAI Chat
Completions e ao Anthropic Messages. Veja também o [corpus e as métricas
de avaliação](docs/evaluation.md).

[Read the English README](README.en.md).
