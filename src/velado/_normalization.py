from dataclasses import dataclass
from unicodedata import category, decimal

from ._types import Span

# Unicode UAX #44: General_Category=Cf, Nd, and the Variation_Selector property.
# https://www.unicode.org/reports/tr44/
_PUNCTUATION = dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe63", "-") | (
    dict.fromkeys("\u2044\u2215", "/")
)


@dataclass(frozen=True, slots=True)
class NormalizedText:
    """Search text and the source interval that produced each character."""

    text: str
    offsets: tuple[Span, ...]
    original_length: int

    def original_span(self, start: int, end: int) -> Span:
        """Project a half-open search interval onto the original string."""
        if not 0 <= start <= end <= len(self.text):
            raise ValueError("normalized offsets are outside the text")
        if start == end:
            offset = self.offsets[start].start if start < len(self.text) else self.original_length
            return Span(offset, offset)
        return Span(self.offsets[start].start, self.offsets[end - 1].end)


def normalize(text: str) -> NormalizedText:
    """Fold decimal digits, width and separators while keeping source offsets."""
    characters: list[str] = []
    offsets: list[Span] = []
    for index, character in enumerate(text):
        # Cf covers zero-width joiners, soft hyphen, BOM and bidi controls.
        if (
            category(character) == "Cf"
            or character == "\u034f"
            or "\u180b" <= character <= "\u180d"
            or character == "\u180f"
            or "\ufe00" <= character <= "\ufe0f"
            or "\U000e0100" <= character <= "\U000e01ef"
        ):
            continue
        if character.isspace():
            if characters and characters[-1] == " ":
                offsets[-1] = Span(offsets[-1].start, index + 1)
                continue
            character = " "
        elif character.isdecimal():
            character = str(decimal(character))
        elif "\uff01" <= character <= "\uff5e":
            character = chr(ord(character) - 0xFEE0)
        else:
            character = _PUNCTUATION.get(character, character)
        characters.append(character)
        offsets.append(Span(index, index + 1))
    return NormalizedText("".join(characters), tuple(offsets), len(text))
