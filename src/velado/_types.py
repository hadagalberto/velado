from dataclasses import dataclass
from enum import StrEnum


class Entity(StrEnum):
    """Identifier families recognized by the deterministic detectors."""

    CPF = "cpf"
    CNPJ = "cnpj"
    CNH = "cnh"
    PIS = "pis"
    TITULO_ELEITOR = "titulo_eleitor"
    RENAVAM = "renavam"
    CNS = "cns"
    CREDIT_CARD = "credit_card"
    PIX_EVP = "pix_evp"
    CEP = "cep"
    PHONE = "phone"
    EMAIL = "email"
    IPV4 = "ipv4"
    IPV6 = "ipv6"
    PLATE = "plate"
    BOLETO = "boleto"


@dataclass(frozen=True, slots=True)
class Span:
    """A half-open interval of Python string offsets."""

    start: int
    end: int

    def __post_init__(self) -> None:
        if not 0 <= self.start <= self.end:
            raise ValueError("expected 0 <= start <= end")


@dataclass(frozen=True, slots=True)
class Finding(Span):
    """A detector result with an exact slice of the original string."""

    entity: Entity
    value: str
    normalized: str
    confidence: float
    detector_id: str

    @property
    def span(self) -> Span:
        return Span(self.start, self.end)
