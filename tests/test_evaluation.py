from collections import Counter
from pathlib import Path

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


def test_documented_baseline_reconciles_with_labels_and_cli(
    capsys: pytest.CaptureFixture[str],
) -> None:
    totals = Counter(
        label.entity for case in (*generate_corpus(), *ADVERSARIAL) for label in case.labels
    )
    # Manual audit of the adversarial annotations: the report about Leão is a
    # person, even though the name stop list suppresses it. An internal protocol
    # and the lot resemble CPFs. The lot and part number also share the CNH/PIS/
    # RENAVAM numeric shapes. The ticket number and broken IPv4 resemble CEPs.
    missed = Counter({Entity.NAME: 1})
    extra = Counter(
        {entity: 2 for entity in (Entity.CPF, Entity.CNH, Entity.PIS, Entity.RENAVAM, Entity.CEP)}
    )
    expected = {}
    for entity in Entity:
        fn = missed[entity]
        fp = extra[entity]
        tp = totals[entity] - fn
        expected[str(entity)] = (
            f"{tp / (tp + fp):.4f}",  # Precision is the fraction of predictions that match.
            f"{tp / (tp + fn):.4f}",  # Recall is the fraction of annotations recovered.
            f"{2 * tp / (2 * tp + fp + fn):.4f}",  # F1 is their harmonic mean.
            str(tp),
            str(fp),
            str(fn),
        )

    assert main(["eval", "--check"]) == 0
    report = [line.split() for line in capsys.readouterr().out.splitlines()[1:]]
    assert {entity: tuple(metrics) for entity, *metrics in report} == expected

    guide = Path(__file__).resolve().parents[1] / "docs" / "evaluation.md"
    rows = (
        line.strip("|").split("|")
        for line in guide.read_text(encoding="utf-8").splitlines()
        if line.startswith("| `")
    )
    documented = {
        entity.strip().strip("`"): tuple(metric.strip() for metric in metrics)
        for entity, *metrics in rows
    }
    assert documented == expected
