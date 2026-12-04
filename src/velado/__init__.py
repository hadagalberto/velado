"""Detection and pseudonymisation of Brazilian personal data in text."""

from ._detection import detect
from ._normalization import NormalizedText, normalize
from ._pseudonym import Strategy, pseudonymize
from ._restore import StreamingRestorer, restore
from ._types import Entity, Finding, Span
from ._vault import CollisionError, EncryptedFileVault, SessionVault, Vault, VaultError
from .ner import NERDetector, NERMatch

__all__ = [
    "CollisionError",
    "EncryptedFileVault",
    "Entity",
    "Finding",
    "NERDetector",
    "NERMatch",
    "NormalizedText",
    "SessionVault",
    "Span",
    "Strategy",
    "StreamingRestorer",
    "Vault",
    "VaultError",
    "detect",
    "normalize",
    "pseudonymize",
    "restore",
]
