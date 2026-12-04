"""Interface for opt-in recognition models."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from .._types import Entity


@dataclass(frozen=True, slots=True)
class NERMatch:
    """An entity with half-open offsets in the original input string."""

    start: int
    end: int
    entity: Entity
    confidence: float


class NERDetector(Protocol):
    @property
    def detector_id(self) -> str: ...

    def __call__(self, text: str, /) -> Iterable[NERMatch]: ...
