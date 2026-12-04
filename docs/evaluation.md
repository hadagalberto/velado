# Avaliação dos detectores

`velado eval` imprime precisão, revocação, F1 e os totais de verdadeiros
positivos (VP), falsos positivos (FP) e falsos negativos (FN) por entidade.
O modo `--check` usa o mesmo corpus e termina com código 1 se a precisão
ou a revocação de qualquer entidade cair abaixo do limiar da tabela. Os
limiares foram fixados na medição inicial e só podem aumentar.

```python
from contextlib import redirect_stdout
from io import StringIO

from velado import Entity
from velado._cli import main
from velado.evaluation import ADVERSARIAL, generate_corpus

corpus = (*generate_corpus(), *ADVERSARIAL)
assert len(corpus) == 64
assert {label.entity for example in corpus for label in example.labels} == set(Entity)
with redirect_stdout(StringIO()) as output:
    assert main(["eval", "--check"]) == 0
assert "ENTITY  PRECISION  RECALL  F1  TP  FP  FN" in output.getvalue()
```

O corpus fixo usa a semente 1729, com 48 textos gerados em português
(chamados de suporte, minutas contratuais, fichas clínicas e conversas de
chat) e 16 casos adversariais escritos à mão. Os rótulos vêm dos campos
interpolados e das anotações manuais. Cada achado precisa coincidir com a
entidade e os dois índices na string original. Uma sobreposição parcial
conta como FP e FN. A pontuação usa a configuração padrão do detector,
que inclui achados de confiança baixa.

| Entidade | VP | FP | FN | Precisão mínima | Revocação mínima |
| --- | ---: | ---: | ---: | ---: | ---: |
| cpf | 14 | 2 | 0 | 14/16 | 1 |
| cnpj | 13 | 0 | 0 | 1 | 1 |
| cnh | 13 | 2 | 0 | 13/15 | 1 |
| pis | 12 | 2 | 0 | 12/14 | 1 |
| titulo_eleitor | 12 | 0 | 0 | 1 | 1 |
| renavam | 12 | 2 | 0 | 12/14 | 1 |
| cns | 12 | 0 | 0 | 1 | 1 |
| credit_card | 12 | 0 | 0 | 1 | 1 |
| pix_evp | 12 | 0 | 0 | 1 | 1 |
| cep | 13 | 2 | 0 | 13/15 | 1 |
| phone | 13 | 0 | 0 | 1 | 1 |
| email | 13 | 0 | 0 | 1 | 1 |
| ipv4 | 12 | 0 | 0 | 1 | 1 |
| ipv6 | 12 | 0 | 0 | 1 | 1 |
| plate | 12 | 0 | 0 | 1 | 1 |
| boleto | 12 | 0 | 0 | 1 | 1 |
| name | 26 | 0 | 1 | 1 | 26/27 |
| address | 13 | 0 | 0 | 1 | 1 |
| birth_date | 12 | 0 | 0 | 1 | 1 |
| age | 12 | 0 | 0 | 1 | 1 |
| rg | 12 | 0 | 0 | 1 | 1 |
| bank_agency | 12 | 0 | 0 | 1 | 1 |
| bank_account | 12 | 0 | 0 | 1 | 1 |

Casos sintéticos revelam regressões dentro da cobertura do corpus. A
medição inicial inclui um nome raro perdido e números administrativos
classificados como dados pessoais. A precisão e a revocação em dados
reais precisam de avaliação própria.

## ReDoS e vazão

A suíte inventaria e testa as expressões regulares da biblioteca com
entradas hostis limitadas. Cada processo de teste tem prazo de 15 segundos
e saída descartada. O teste cobre os padrões e as entradas exercitados.
A complexidade em entradas arbitrárias permanece sem garantia.

Defina `VELADO_BENCHMARK=1` no ambiente e execute
`python -m pytest -s tests/test_throughput.py` para medir KiB/s para três
tamanhos de entrada. Nesse modo o teste também compara os tempos conforme
a entrada dobra. A suíte padrão verifica a contagem de achados sem
comparar tempos de execução.
