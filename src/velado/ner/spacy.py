"""Adapter for a caller-supplied spaCy pipeline."""

from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import Protocol

from .._types import Entity
from . import NERMatch


class _Span(Protocol):
    @property
    def start_char(self) -> int: ...

    @property
    def end_char(self) -> int: ...

    @property
    def label_(self) -> str: ...


class _Doc(Protocol):
    @property
    def ents(self) -> Iterable[_Span]: ...


class SpacyNER:
    """Map spaCy labels from a loaded Language pipeline to velado entities."""

    detector_id = "ner.spacy"

    def __init__(
        self,
        model: Callable[[str], _Doc],
        *,
        labels: Mapping[str, Entity] | None = None,
        confidence: float = 0.8,
    ) -> None:
        if not 0 <= confidence <= 1:
            raise ValueError("spaCy confidence must be in [0, 1]")
        self._model = model
        self._labels = {"PER": Entity.NAME, "PERSON": Entity.NAME}
        if labels is not None:
            self._labels = dict(labels)
        self._confidence = confidence

    def __call__(self, text: str, /) -> Iterator[NERMatch]:
        for span in self._model(text).ents:
            if (entity := self._labels.get(span.label_)) is not None:
                yield NERMatch(span.start_char, span.end_char, entity, self._confidence)
