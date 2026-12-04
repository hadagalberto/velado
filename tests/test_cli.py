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


def test_cli_session_and_jsonl_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("VELADO_VAULT_KEY", bytes(range(32)).hex())
    input_path = tmp_path / "input.jsonl"
    input_path.write_bytes(
        b'{"text":"CPF 123.456.789-09", "id": 1}\r\n{"text":"Idade: 42", "id": 2}\n'
    )
    args = ["--session", "batch-1", "--vault-dir", str(tmp_path), "--jsonl"]
    assert main(["pseudonymize", str(input_path), *args, "--strategy", "age=mask"]) == 0
    result = capsys.readouterr()
    assert [json.loads(line) for line in result.out.splitlines()] == [
        {"text": "CPF <<CPF_1>>", "id": 1},
        {"text": "Idade: **", "id": 2},
    ]
    assert not result.err
    input_path.write_bytes(result.out.lower().encode())
    assert main(["restore", str(input_path), *args]) == 0
    assert [json.loads(line) for line in capsys.readouterr().out.splitlines()] == [
        {"text": "cpf 123.456.789-09", "id": 1},
        {"text": "idade: **", "id": 2},
    ]


def test_cli_malformed_batch_record_and_path_traversal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("VELADO_VAULT_KEY", bytes(range(32)).hex())
    path = tmp_path / "input"
    path.write_bytes(b'{"text":"Idade: 42"}\n{"text":42,"private":"synthetic-fixture"}\n')
    args = ["--session", "test", "--vault-dir", str(tmp_path), "--jsonl"]
    assert main(["pseudonymize", str(path), *args]) == 1
    output = capsys.readouterr()
    assert json.loads(output.out) == {"text": "Idade: <<IDADE_1>>"}
    assert "line 2" in output.err and "synthetic-fixture" not in output.err
    with pytest.raises(SystemExit) as error:
        main(["pseudonymize", str(path), "--vault-dir", str(tmp_path), "--session", "../escape"])
    assert error.value.code == 2


def test_cli_plain_stdin_is_utf8_and_preserves_line_endings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("VELADO_VAULT_KEY", bytes(range(32)).hex())
    options = ["--session", "plain", "--vault-dir", str(tmp_path)]
    original = "Exemplo ☕\r\nCPF 123.456.789-09"
    expected = "Exemplo ☕\r\nCPF <<CPF_1>>"
    with TextIOWrapper(BytesIO(original.encode()), encoding="utf-8") as stdin:
        monkeypatch.setattr(sys, "stdin", stdin)
        assert main(["pseudonymize", "-", *options, "--strategy", "token"]) == 0
    assert capsys.readouterr().out.encode() == expected.encode()
    with TextIOWrapper(BytesIO(expected.encode()), encoding="utf-8") as stdin:
        monkeypatch.setattr(sys, "stdin", stdin)
        assert main(["restore", "-", *options, "--plain"]) == 0
    assert capsys.readouterr().out.encode() == original.encode()
