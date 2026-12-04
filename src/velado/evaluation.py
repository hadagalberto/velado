"""Generate synthetic annotated Portuguese records and score exact-span detection."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from random import Random
from types import MappingProxyType

from ._detection import detect
from ._types import Entity, Span

# Milestone 4 baseline, seeded 48-document corpus and 16 independently annotated
# adversarial records. Keep the exact ratios and only raise these floors.
THRESHOLDS = MappingProxyType(
    {
        **dict.fromkeys(Entity, (1.0, 1.0)),
        Entity.CPF: (14 / 16, 1.0),
        Entity.CNH: (13 / 15, 1.0),
        Entity.PIS: (12 / 14, 1.0),
        Entity.RENAVAM: (12 / 14, 1.0),
        Entity.CEP: (13 / 15, 1.0),
        Entity.NAME: (1.0, 26 / 27),
    }
)


@dataclass(frozen=True, slots=True)
class Label:
    entity: Entity
    span: Span


@dataclass(frozen=True, slots=True)
class Example:
    genre: str
    text: str
    labels: tuple[Label, ...]


@dataclass(frozen=True, slots=True)
class Score:
    tp: int
    fp: int
    fn: int

    @property
    def precision(self) -> float:
        return self.tp / max(1, self.tp + self.fp)

    @property
    def recall(self) -> float:
        return self.tp / max(1, self.tp + self.fn)

    @property
    def f1(self) -> float:
        return 2 * self.tp / max(1, 2 * self.tp + self.fp + self.fn)


def _example(genre: str, *parts: str | tuple[Entity, str]) -> Example:
    offset = 0
    text: list[str] = []
    labels: list[Label] = []
    for part in parts:
        if isinstance(part, str):
            value = part
        else:
            entity, value = part
            labels.append(Label(entity, Span(offset, offset + len(value))))
        text.append(value)
        offset += len(value)
    return Example(genre, "".join(text), tuple(labels))


def _cpf(sequence: int) -> str:
    # The nine-digit seed is synthetic. ENEM 2009 question 158 calculates the
    # DVs using weights 1..9, then 0..9, mapping remainder 10 to zero.
    digits = [int(char) for char in f"{sequence:09d}"]
    digits.append(sum(weight * digit for weight, digit in enumerate(digits, 1)) % 11 % 10)
    digits.append(sum(weight * digit for weight, digit in enumerate(digits)) % 11 % 10)
    value = "".join(map(str, digits))
    return f"{value[:3]}.{value[3:6]}.{value[6:9]}-{value[9:]}"


def generate_corpus(*, seed: int = 1729, rounds: int = 12) -> tuple[Example, ...]:
    """Generate four documents per round, with annotations fixed by interpolation."""
    if rounds < 1:
        raise ValueError("rounds must be positive")
    rng = Random(seed)
    examples: list[Example] = []
    for index in range(rounds):
        case = rng.randrange(1000, 9999)
        cpf = _cpf(rng.randrange(100_000_000, 999_999_999))
        # Documentation prefixes/domains (RFC 5737, RFC 3849, RFC 2606), reserved
        # sandbox PANs and by-construction strings. No contacts were collected.
        examples.extend(
            (
                _example(
                    "support",
                    f"Chamado {case:04d} reaberto após falha no portal. Cliente: ",
                    (Entity.NAME, ("Marina da Luz", "Paulo de Melo", "Rosa de Almeida")[index % 3]),
                    "; CPF: ",
                    (Entity.CPF, cpf),
                    "; e-mail para retorno: ",
                    (Entity.EMAIL, f"suporte-{case}@example.com"),
                    "; IP do teste: ",
                    (Entity.IPV4, f"192.0.2.{1 + case % 254}"),
                    " e IPv6: ",
                    (Entity.IPV6, f"2001:db8::{case:x}"),
                    ". Cartão de crédito: ",
                    (Entity.CREDIT_CARD, "4242 4242 4242 4242"),
                    ". Solicita a revisão do bloqueio.",
                ),
                _example(
                    "contract",
                    "Minuta de cessão de veículo. CNPJ: ",
                    (Entity.CNPJ, ("12.345.678/0001-95", "12.ABC.345/01DE-35")[index % 2]),
                    "; CNH: ",
                    (Entity.CNH, "000000005-51"),
                    "; placa: ",
                    (Entity.PLATE, ("ZZZ-1234", "ZZZ1A23")[index % 2]),
                    "; Renavam: ",
                    (Entity.RENAVAM, "0000000123-6"),
                    ". O sinal será pago na agência: ",
                    (Entity.BANK_AGENCY, f"{case}-X"),
                    "; conta-corrente: ",
                    (Entity.BANK_ACCOUNT, f"00{case}-4"),
                    ". A quitação depende da compensação.",
                ),
                _example(
                    "clinical",
                    "Ficha de triagem. Paciente: ",
                    (Entity.NAME, ("Ana de Lima", "Lucas da Cunha", "Rosa da Silva")[index % 3]),
                    "; nascida em: ",
                    (Entity.BIRTH_DATE, f"14/05/{1970 + case % 24}"),
                    "; idade: ",
                    (Entity.AGE, str(2025 - (1970 + case % 24))),
                    "; CNS: ",
                    (Entity.CNS, "700000000000005"),
                    "; RG: ",
                    (Entity.RG, f"12.340.{case % 1000:03d}-X"),
                    ". Endereço: ",
                    (Entity.ADDRESS, f"Rua das Brumas, {1 + case % 99}, sala 2"),
                    "; CEP de correspondência: ",
                    (Entity.CEP, f"98000-{case % 1000:03d}"),
                    ". Retorno previsto na próxima semana.",
                ),
                _example(
                    "chat",
                    "oi! confere os dados do cadastro? whats / celular: ",
                    (Entity.PHONE, f"(11) 90000-{case:04d}"),
                    "; NIS: ",
                    (Entity.PIS, "123.45678.90-0"),
                    "; título eleitoral: ",
                    (Entity.TITULO_ELEITOR, "0000 0014 0116"),
                    ". pix aleatório: ",
                    (Entity.PIX_EVP, f"00000000-0000-4000-8000-{case:012x}"),
                    "; boleto: ",
                    (Entity.BOLETO, "10490.05505 77222.133348 77777.777713 4 32420000032112"),
                    ". me chama quando der 🙂",
                ),
            )
        )
    return tuple(examples)


# Explicit narrative context determines labels. A typo in a reported identifier
# is still sensitive. A superficially similar order, code or city is negative.
ADVERSARIAL = (
    _example(
        "adversarial", "CPF: ", (Entity.CPF, "１２３.４５６.\n７８９-０\u200b９"), "; confirmado."
    ),
    _example("adversarial", "CPF informado com erro: CPF: ", (Entity.CPF, "123.456.789-08"), "."),
    _example("adversarial", "O protocolo interno é 123.456.789-08. Pode encerrar."),
    _example("adversarial", "CNH: ", (Entity.CNH, "000\u200b000\r\n005-52"), "; DV divergente."),
    _example("adversarial", "CNPJ: ", (Entity.CNPJ, "１２.aBc.٣٤٥ / 01dE−35"), "; anexo."),
    _example("adversarial", "A cor é Rosa. A Luz apagou. Leão é o mascote. Cidade: São Paulo."),
    _example("adversarial", "Marca: Rosa de Almeida. A cidade de São Paulo fica no Sudeste."),
    _example(
        "adversarial",
        "Paciente: ",
        (Entity.NAME, "Rosa"),
        "; cliente: ",
        (Entity.NAME, "Paulo"),
        "; responsável: ",
        (Entity.NAME, "Leão"),
        ". O registro é sintético.",
    ),
    _example(
        "adversarial",
        "Endereço: ",
        (Entity.ADDRESS, "Travessa dos Ventos, 42, bairro Brumas, São Paulo/SP, CEP 98000-123"),
        "; CEP: ",
        (Entity.CEP, "98000-124"),
        ".",
    ),
    _example(
        "adversarial", "Novo chamado 80001234; entrada da peça 12345678900; lote 22222222222."
    ),
    _example("adversarial", "Reunião em 31/12/2024. O plano tem 7 anos. Pedido de 12345 reais."),
    _example("adversarial", "Nascido em 31/02/2000. RG: 12-Z. Agência: 123456. Conta: 12."),
    _example("adversarial", "A lista de entradas inválidas contém <foo..bar@example.invalid>."),
    _example("adversarial", "DNS falhou em 192.0.2.999 e 2001:db8:::a; foi só um teste."),
    _example(
        "adversarial",
        "contato: ",
        (Entity.EMAIL, '"fixture probe"@example.org'),
        "; tel: ",
        (Entity.PHONE, "+５５ (１１) ９０１２３−４５６７"),
        ".",
    ),
    _example(
        "adversarial",
        "pix v1: 00000000-0000-1000-8000-000000000000; placa: ZZZZ-1234.",
    ),
)


def evaluate(examples: Iterable[Example]) -> dict[Entity, Score]:
    """Score an exact entity and original half-open offset match as a true positive."""
    tp: Counter[Entity] = Counter()
    fp: Counter[Entity] = Counter()
    fn: Counter[Entity] = Counter()
    for example in examples:
        expected = set(example.labels)
        actual = {Label(finding.entity, finding.span) for finding in detect(example.text)}
        tp.update(label.entity for label in actual & expected)
        fp.update(label.entity for label in actual - expected)
        fn.update(label.entity for label in expected - actual)
    return {entity: Score(tp[entity], fp[entity], fn[entity]) for entity in Entity}
