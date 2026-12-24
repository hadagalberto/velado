# velado

Python library and CLI for detecting Brazilian personal data in text,
replacing detected values before sending text to an LLM, and restoring
pseudonyms in the response, including while it streams.

## Installation

Use Python 3.11 through 3.14. With Git on your `PATH` and access to the
repository, install directly from source in your chosen Python environment.

~~~sh
python -m pip install "velado @ git+https://github.com/hadagalberto/velado.git"
~~~

If you already have a checkout, run this from the repository root.

~~~sh
python -m pip install .
~~~

To pin a Git installation, append `@` and the full commit SHA to the URL.
The project is distributed through its Git repository. The `crypto`, `openai`,
`anthropic`, and `spacy` extras are optional. [pip installation syntax](https://pip.pypa.io/en/stable/topics/vcs-support/#git).

## Detect and restore

```python
from velado import Entity, detect

# RFC 2606 §3 reserves example.com for documentation.
# https://www.rfc-editor.org/rfc/rfc2606.html#section-3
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
prompt = pseudonymize("CPF 123.456.789-09", vault)
assert prompt == "CPF <<CPF_1>>"
# Simulated response. The same vault restores the original spelling.
answer = restore("Document: <<cpf_1>>.", vault)
assert answer == "Document: 123.456.789-09."
vault.destroy()
```

For JSON records, `pseudonymize_data` reads field names as context and `restore_data`
reverses it. See [structured data](docs/integrations.md#dados-estruturados).

## Documentation

The detailed guides are in Brazilian Portuguese.

- Per-entity choices, encrypted vaults, and CLI batch mode. [Strategies](docs/strategies.md).
- Incremental restoration and JSON strings. [Streaming](docs/streaming.md).
- OpenAI Chat Completions and Anthropic Messages. [Integrations](docs/integrations.md).
- Precision, recall, and F1 on synthetic text. [Evaluation](docs/evaluation.md).
- Pseudonymisation, reidentification risk, and legal limits. [LGPD](docs/lgpd.md).
- [Contributing](CONTRIBUTING.md), [changelog](CHANGELOG.md), and [license](LICENSE).

[Leia em português](README.md).
