# velado

Python library for detecting and pseudonymising Brazilian personal data in text. To install from a checkout,
use Python 3.11 or newer and run `python -m pip install .` from the repository root.

```python
from velado import Entity, detect

[finding] = detect("Contact: Sample@EXAMPLE.COM.", entities=[Entity.EMAIL])
assert finding.value == "Sample@EXAMPLE.COM"
assert finding.normalized == "Sample@example.com"
```

See the [detector formats, confidence levels and limitations](docs/detectors.md).
Run `velado scan - --format json` to scan UTF-8 text from standard input, or replace `-`
with a filename to scan a file.

Keep a session vault to restore pseudonyms in the model's response.

```python
from velado import SessionVault, pseudonymize, restore

vault = SessionVault()
assert pseudonymize("CPF 123.456.789-09", vault) == "CPF <<CPF_1>>"
assert restore("Document: <<cpf_1>>.", vault) == "Document: 123.456.789-09."
vault.destroy()
```

See the [strategies, encrypted vault, and CLI usage](docs/strategies.md) and
[streaming restoration](docs/streaming.md).

The [SDK adapters](docs/integrations.md) connect the vault to OpenAI Chat
Completions and Anthropic Messages. See the [evaluation corpus and
metrics](docs/evaluation.md) for detector coverage.

[Leia em português](README.md).
