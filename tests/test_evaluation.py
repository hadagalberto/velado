import pytest

from velado import Entity, Span
from velado._cli import main
from velado.evaluation import (
    ADVERSARIAL,
    Example,
    Label,
    Score,
    evaluate,
    generate_corpus,
)


def test_generation_is_repeatable_and_labels_original_text() -> None:
    cases = generate_corpus(seed=7, rounds=2)
    assert cases == generate_corpus(seed=7, rounds=2)
    assert cases != generate_corpus(seed=8, rounds=2)
    assert {case.genre for case in cases} == {"support", "contract", "clinical", "chat"}
    assert {label.entity for case in cases for label in case.labels} == set(Entity)
    for case in (*cases, *ADVERSARIAL):
        assert len(case.labels) == len(set(case.labels))
        assert all(
            0 <= label.span.start < label.span.end <= len(case.text) for label in case.labels
        )
    # The source annotations include the line break and zero-width character verbatim.
    assert any(
        case.text[label.span.start : label.span.end] == "１２３.４５６.\n７８９-０\u200b９"
        for case in ADVERSARIAL
        for label in case.labels
    )


def test_exact_span_metrics_count_wrong_entity_and_partial_overlap() -> None:
    # Prefixing the third address with an adjacent character yields one miss and
    # one false positive for the same entity. The unlabelled second is a false positive.
    text = "fixture@example.com; probe@example.org; note@example.net"
    examples = (
        Example(
            "test", text, (Label(Entity.EMAIL, Span(0, 19)), Label(Entity.EMAIL, Span(41, 56)))
        ),
        Example("test", "CPF: 123.456.789-09", (Label(Entity.CNH, Span(5, 19)),)),
    )
    scores = evaluate(examples)
    assert scores[Entity.EMAIL] == Score(tp=1, fp=2, fn=1)
    assert scores[Entity.EMAIL].precision == 1 / 3
    assert scores[Entity.EMAIL].recall == 1 / 2
    assert scores[Entity.EMAIL].f1 == 2 / 5
    assert scores[Entity.CPF] == Score(tp=0, fp=1, fn=0)
    assert scores[Entity.CNH] == Score(tp=0, fp=0, fn=1)
    assert scores[Entity.CNH].precision == scores[Entity.CNH].f1 == 0


def test_cli_reports_and_gates_per_entity(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # One match for each entity in the shipped corpus stops a vacuous 0/0 score
    # from passing. Force a detector regression to exercise the failing exit status.
    assert main(["eval", "--check"]) == 0
    report = capsys.readouterr().out.splitlines()
    assert report[0].split() == ["ENTITY", "PRECISION", "RECALL", "F1", "TP", "FP", "FN"]
    assert {line.split()[0] for line in report[1:]} == set(Entity)
    monkeypatch.setattr("velado.evaluation.detect", lambda _: [])
    assert main(["eval"]) == 0
    assert main(["eval", "--check"]) == 1
    assert "cpf" in capsys.readouterr().err
