"""Deterministic detection of Brazilian personal data in text."""

from ._detection import detect
from ._normalization import NormalizedText, normalize
from ._types import Entity, Finding, Span

__all__ = ["Entity", "Finding", "NormalizedText", "Span", "detect", "normalize"]
