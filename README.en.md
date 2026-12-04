# velado

Python library for detecting Brazilian identifiers in text. To install from a checkout,
use Python 3.11 or newer and run `python -m pip install .` from the repository root.

```python
from velado import Entity, detect

[finding] = detect("Contact: Sample@EXAMPLE.COM.", entities=[Entity.EMAIL])
assert finding.value == "Sample@EXAMPLE.COM"
assert finding.normalized == "Sample@example.com"
```

See the [detector formats, confidence levels and limitations](docs/detectors.md).
[Leia em português](README.md).
