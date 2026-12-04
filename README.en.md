# velado

Python library for detecting Brazilian personal data in text. To install from a checkout,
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

[Leia em português](README.md).
