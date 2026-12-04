from types import SimpleNamespace
from typing import cast

import pytest

from velado import Entity, NERMatch, detect
from velado.ner.spacy import SpacyNER


def test_spacy_adapter_uses_original_character_offsets_and_ignores_other_labels() -> None:
    # spaCy Span.start_char/end_char are character offsets into the input Doc.
    # https://spacy.io/api/span#attributes
    original = "📄\r\nNome: Zorbélia; lugar: Ilha Inventada."

    def model(text: str) -> SimpleNamespace:
        assert text == original
        return SimpleNamespace(
            ents=[
                SimpleNamespace(start_char=9, end_char=17, label_="PER"),
                SimpleNamespace(start_char=26, end_char=40, label_="LOC"),
            ]
        )

    # The field label alone now yields a rule match at 0.8 for an unlisted
    # capitalised token. A more confident model result replaces it.
    [rule] = detect(original, entities=[Entity.NAME])
    assert (rule.value, rule.confidence, rule.detector_id) == ("Zorbélia", 0.8, "name")
    [finding] = detect(original, ner=SpacyNER(model, confidence=0.9))
    assert (finding.start, finding.end, finding.entity, finding.value) == (
        9,
        17,
        Entity.NAME,
        "Zorbélia",
    )
    assert (finding.normalized, finding.confidence, finding.detector_id) == (
        "Zorbélia",
        0.9,
        "ner.spacy",
    )
    [location] = detect(
        original, entities=[Entity.ADDRESS], ner=SpacyNER(model, labels={"LOC": Entity.ADDRESS})
    )
    assert location.value == "Ilha Inventada"
    assert detect(original, entities=[Entity.CPF], ner=SpacyNER(model)) == []


def test_ner_resolves_duplicate_and_overlapping_matches() -> None:
    # The model tries to swallow a validated CPF and supplies duplicate names.
    # The stronger complete name wins over both its prefix and the name rule.
    text = "CPF: 123.456.789-09; Ana da Cunha; Zorbélia"

    class Model:
        detector_id = "ner.fake"

        def __call__(self, source: str) -> list[NERMatch]:
            assert source == text
            return [
                NERMatch(0, 21, Entity.NAME, 1.0),
                NERMatch(21, 24, Entity.NAME, 0.91),
                NERMatch(21, 33, Entity.NAME, 0.97),
                NERMatch(21, 33, Entity.NAME, 0.97),
                NERMatch(35, 43, Entity.NAME, 0.75),
            ]

    assert [(f.value, f.detector_id) for f in detect(text, ner=Model())] == [
        ("123.456.789-09", "cpf"),
        ("Ana da Cunha", "ner.fake"),
        ("Zorbélia", "ner.fake"),
    ]


@pytest.mark.parametrize(
    ("start", "end", "confidence"),
    [
        (-1, 2, 0.9),
        (0, 0, 0.9),
        (3, 2, 0.9),
        (0, 50, 0.9),
        (0, 1, float("nan")),
        (0, 1, float("inf")),
        (0, 1, -0.1),
        (0, 1, 1.1),
    ],
)
def test_invalid_ner_results_raise(start: int, end: int, confidence: float) -> None:
    class Model:
        detector_id = "ner.bad"

        def __call__(self, text: str) -> list[NERMatch]:
            return [NERMatch(start, end, Entity.NAME, confidence)]

    with pytest.raises(ValueError, match="NER"):
        detect("Zorbélia", ner=Model())


def test_invalid_spacy_confidence_raises() -> None:
    with pytest.raises(ValueError, match="confidence"):
        SpacyNER(lambda text: SimpleNamespace(ents=[]), confidence=1.1)


@pytest.mark.parametrize(
    ("detector_id", "entity", "error"),
    [
        ("   ", Entity.NAME, "detector_id"),
        ("ner.bad", cast(Entity, "name"), "match entity"),
    ],
)
def test_malformed_ner_metadata_is_rejected(detector_id: str, entity: Entity, error: str) -> None:
    class Model:
        def __init__(self, detector_id: str) -> None:
            self.detector_id = detector_id

        def __call__(self, text: str) -> list[NERMatch]:
            return [NERMatch(0, 1, entity, 0.9)]

    with pytest.raises(ValueError, match=error):
        detect("Zorbélia", ner=Model(detector_id))
