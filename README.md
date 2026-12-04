# velado

Biblioteca Python para detectar identificadores brasileiros em texto. A instalação a partir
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
[Read the English README](README.en.md).
