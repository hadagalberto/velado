# Avaliação dos detectores

`velado eval` imprime precisão, revocação, F1 e os totais de verdadeiros
positivos (VP), falsos positivos (FP) e falsos negativos (FN) por entidade.
O modo `--check` usa o mesmo corpus e termina com código 1 se a precisão
ou a revocação de qualquer entidade cair abaixo da linha de base. Os
limiares usam os valores exatos, antes do arredondamento, e só podem aumentar.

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

## Resultados

A tabela apresenta a medição atual, com quatro casas decimais como na CLI.
Na linha de base, a precisão mínima é de 14/16 para CPF, 13/15 para CNH e
CEP, 12/14 para PIS e RENAVAM e 1 para as demais entidades. A revocação
mínima é 1 para todas as entidades. A revisão de 2026-12 elevou a
revocação mínima de nomes de 26/27 para 1.

| Entidade | Precisão | Revocação | F1 | VP | FP | FN |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `cpf` | 0.8750 | 1.0000 | 0.9333 | 14 | 2 | 0 |
| `cnpj` | 1.0000 | 1.0000 | 1.0000 | 13 | 0 | 0 |
| `cnh` | 0.8667 | 1.0000 | 0.9286 | 13 | 2 | 0 |
| `pis` | 0.8571 | 1.0000 | 0.9231 | 12 | 2 | 0 |
| `titulo_eleitor` | 1.0000 | 1.0000 | 1.0000 | 12 | 0 | 0 |
| `renavam` | 0.8571 | 1.0000 | 0.9231 | 12 | 2 | 0 |
| `cns` | 1.0000 | 1.0000 | 1.0000 | 12 | 0 | 0 |
| `credit_card` | 1.0000 | 1.0000 | 1.0000 | 12 | 0 | 0 |
| `pix_evp` | 1.0000 | 1.0000 | 1.0000 | 12 | 0 | 0 |
| `cep` | 0.8667 | 1.0000 | 0.9286 | 13 | 2 | 0 |
| `phone` | 1.0000 | 1.0000 | 1.0000 | 13 | 0 | 0 |
| `email` | 1.0000 | 1.0000 | 1.0000 | 13 | 0 | 0 |
| `ipv4` | 1.0000 | 1.0000 | 1.0000 | 12 | 0 | 0 |
| `ipv6` | 1.0000 | 1.0000 | 1.0000 | 12 | 0 | 0 |
| `plate` | 1.0000 | 1.0000 | 1.0000 | 12 | 0 | 0 |
| `boleto` | 1.0000 | 1.0000 | 1.0000 | 12 | 0 | 0 |
| `name` | 1.0000 | 1.0000 | 1.0000 | 27 | 0 | 0 |
| `address` | 1.0000 | 1.0000 | 1.0000 | 13 | 0 | 0 |
| `birth_date` | 1.0000 | 1.0000 | 1.0000 | 12 | 0 | 0 |
| `age` | 1.0000 | 1.0000 | 1.0000 | 12 | 0 | 0 |
| `rg` | 1.0000 | 1.0000 | 1.0000 | 12 | 0 | 0 |
| `bank_agency` | 1.0000 | 1.0000 | 1.0000 | 12 | 0 | 0 |
| `bank_account` | 1.0000 | 1.0000 | 1.0000 | 12 | 0 | 0 |

Os 64 textos somam 299 verdadeiros positivos, 10 falsos positivos e nenhum
falso negativo. `Leão` com indicação de pessoa é reconhecido como nome,
porque consta do ranking de sobrenomes. Os falsos positivos incluem números administrativos e um IPv4
inválido com forma de CEP. Nenhum dado de produção foi usado para estimar
a cobertura dos detectores.

O gerador varia nomes, CPF, e-mail, IPs, telefone, datas, idades, RG, conta,
agência, CEP, Pix e endereço a cada rodada, mas repete um único valor de
cartão, CNH, RENAVAM, CNS, PIS, título de eleitor e boleto, e alterna dois
CNPJs e duas placas. Para essas entidades, a revocação 1 mede a robustez
aos quatro modelos de texto e à formatação, não a diversidade de valores.
Os testes de propriedade em `tests/test_review_properties.py` cobrem
ruído de formatação e dígitos Unicode nesses identificadores.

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

Uma execução local em Windows com Python 3.11 mediu 374,2, 444,9 e
265,2 KiB/s para 4.608, 9.216 e 18.432 bytes, respectivamente. A entrada
consistia na repetição de um mesmo registro sintético com CPF e e-mail.
Os números variam com a máquina e a carga de trabalho.
