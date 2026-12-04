"""Detection of Brazilian personal data in text."""

from ._detection import detect
from ._normalization import NormalizedText, normalize
from ._types import Entity, Finding, Span
from .ner import NERDetector, NERMatch

__all__ = [
    "Entity",
    "Finding",
    "NERDetector",
    "NERMatch",
    "NormalizedText",
    "Span",
    "detect",
    "normalize",
]
