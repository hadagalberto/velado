from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from enum import IntEnum

from ._types import Entity


class Evidence(IntEnum):
    NAME_OR_NER = 0
    PARTIAL_NUMBER = 1
    BARE_NUMBER = 2
    CONVENTIONAL_MASK = 3
    DISTINCT_FORMAT = 4
    LABELLED_CEP = 5
    ADDRESS = 6
    CONTEXTUAL_NUMBER = 7
    LABELLED_IDENTIFIER = 8


@dataclass(frozen=True, slots=True)
class Candidate:
    start: int
    end: int
    entity: Entity
    normalized: str | None
    evidence: Evidence
    quality: int = 1
    confidence: float = 1.0
    detector_id: str = ""

    @property
    def rank(self) -> tuple[Evidence, int, float, int]:
        # Preserve checksum/shape ranking and canonical width for the deterministic detectors.
        width = (
            len(self.normalized)
            if self.evidence is not Evidence.NAME_OR_NER and self.normalized is not None
            else self.end - self.start
        )
        return self.evidence, self.quality, self.confidence, width


def select(candidates: Iterable[Candidate], length: int) -> list[Candidate]:
    by_rank: dict[tuple[Evidence, int, float, int], list[Candidate]] = defaultdict(list)
    for candidate in candidates:
        by_rank[candidate.rank].append(candidate)
    occupied = bytearray(length)
    accepted: dict[int, dict[Entity, Candidate]] = {}
    for rank in sorted(by_rank, reverse=True):
        for candidate in sorted(by_rank[rank], key=lambda match: (match.start, match.detector_id)):
            left, right = candidate.start, candidate.end
            if left in accepted:
                previous = next(iter(accepted[left].values()))
                if previous.end == right and previous.rank == rank:
                    accepted[left].setdefault(candidate.entity, candidate)
            elif occupied.find(b"\1", left, right) == -1:
                accepted[left] = {candidate.entity: candidate}
                occupied[left:right] = b"\1" * (right - left)
    return [
        candidate for start in sorted(accepted) for _, candidate in sorted(accepted[start].items())
    ]
