import json
import runpy
import sys
from io import BytesIO, TextIOWrapper
from pathlib import Path

import pytest

from velado._cli import main


def test_scan_file_json_keeps_utf8_and_original_newlines(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    filename = tmp_path / "dados de teste.txt"
    # Python indices count the emoji as one character and CRLF as two.
    filename.write_bytes("📄\r\nIdade: 42".encode())
    assert main(["scan", str(filename), "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == [
        {
            "start": 10,
            "end": 12,
            "entity": "age",
            "value": "42",
            "normalized": "42",
            "confidence": 0.95,
            "detector_id": "age",
        }
    ]


def test_module_entry_point_and_table_escape_control_characters(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    original = "Paciente: Ana\tSilva; CPF 123.456.789-08"
    with TextIOWrapper(BytesIO(original.encode()), encoding="utf-8") as stdin:
        monkeypatch.setattr(sys, "stdin", stdin)
        monkeypatch.setattr(sys, "argv", ["velado", "scan", "-", "--no-invalid"])
        with pytest.raises(SystemExit) as error:
            runpy.run_module("velado", run_name="__main__")
    assert error.value.code == 0
    out = capsys.readouterr().out
    # A literal tab in the finding would inject a column into the table.
    assert out.splitlines() == [
        "START  END  ENTITY  CONFIDENCE  VALUE",
        '10  19  name  0.95  "Ana\\tSilva"',
    ]


def test_readme_scan_command(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with TextIOWrapper(BytesIO(b"Idade: 42"), encoding="utf-8") as stdin:
        monkeypatch.setattr(sys, "stdin", stdin)
        assert main(["scan", "-", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == [
        {
            "start": 7,
            "end": 9,
            "entity": "age",
            "value": "42",
            "normalized": "42",
            "confidence": 0.95,
            "detector_id": "age",
        }
    ]


def test_scan_filter_and_empty_output(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "input.txt"
    path.write_text("Idade: 42", encoding="utf-8")
    assert main(["scan", str(path), "--entity", "rg", "--entity", "cpf", "--format", "json"]) == 0
    assert capsys.readouterr().out == "[]\n"


@pytest.mark.parametrize("content", [None, b"\xff\xfe"])
def test_scan_input_failure(
    content: bytes | None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "input.txt"
    if content is not None:
        path.write_bytes(content)
    assert main(["scan", str(path), "--format", "json"]) == 1
    result = capsys.readouterr()
    assert result.out == ""
    assert result.err.startswith("velado: ")


def test_bad_arguments(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as error:
        main(["scan", "-", "--entity", "invented"])
    assert error.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


def test_table_does_not_emit_terminal_or_bidi_controls(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = "CPF 123.\u202e456.\ufeff789-09"
    path = tmp_path / "input.txt"
    path.write_text(text, encoding="utf-8")
    assert main(["scan", str(path)]) == 0
    assert capsys.readouterr().out.splitlines()[1] == (
        '4  20  cpf  1.00  "123.\\u202e456.\\ufeff789-09"'
    )
