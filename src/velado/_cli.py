import argparse
import json
import re
import sys
from collections.abc import Sequence
from contextlib import nullcontext
from dataclasses import asdict
from pathlib import Path
from typing import NoReturn

from ._detection import detect
from ._pseudonym import Strategy, pseudonymize
from ._restore import restore
from ._types import Entity
from ._vault import EncryptedFileVault, VaultError
from .evaluation import ADVERSARIAL, THRESHOLDS, evaluate, generate_corpus


def _scan(args: argparse.Namespace) -> int:
    try:
        content = sys.stdin.buffer.read() if args.file == "-" else Path(args.file).read_bytes()
        text = content.decode("utf-8")
    except (OSError, UnicodeError) as error:
        print(f"velado: {str(error)!a}", file=sys.stderr)
        return 1

    entities = None if args.entity is None else map(Entity, args.entity)
    findings = detect(text, entities=entities, report_invalid=not args.no_invalid)
    if args.format == "json":
        print(json.dumps([asdict(finding) for finding in findings]))
    else:
        print("START  END  ENTITY  CONFIDENCE  VALUE")
        for finding in findings:
            display = json.dumps(finding.value)
            print(
                f"{finding.start}  {finding.end}  {finding.entity}  "
                f"{finding.confidence:.2f}  {display}"
            )
    return 0


def _eval(*, check: bool) -> int:
    scores = evaluate((*generate_corpus(), *ADVERSARIAL))
    print("ENTITY  PRECISION  RECALL  F1  TP  FP  FN")
    failed = False
    for entity, score in scores.items():
        print(
            f"{entity:16} {score.precision:9.4f} {score.recall:7.4f} {score.f1:7.4f}"
            f" {score.tp:3} {score.fp:3} {score.fn:3}"
        )
        precision, recall = THRESHOLDS[entity]
        if check and (score.precision < precision or score.recall < recall):
            print(
                f"velado: {entity} below baseline (P >= {precision:.4f}, R >= {recall:.4f})",
                file=sys.stderr,
            )
            failed = True
    return int(failed)


def _session(value: str) -> str:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", value):
        raise argparse.ArgumentTypeError("use 1 to 64 lowercase ASCII letters, digits, _ or -")
    return value


def _strategy(value: str) -> tuple[Entity | None, Strategy]:
    entity, separator, strategy = value.partition("=")
    try:
        return (Entity(entity), Strategy(strategy)) if separator else (None, Strategy(entity))
    except ValueError:
        choices = ", ".join(Strategy)
        raise argparse.ArgumentTypeError(f"use STRATEGY or ENTITY=STRATEGY ({choices})") from None


def _invalid_constant(_: str) -> NoReturn:
    raise ValueError("expected a JSON value")


def _transform(args: argparse.Namespace) -> int:
    writing = args.command == "pseudonymize"
    line_number = 0
    try:
        directory = args.vault_dir
        if writing:
            # Owner-only for a new directory; an existing one keeps its mode.
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        vault = EncryptedFileVault(
            directory / f"session-{args.session}.sqlite3",
            create=writing,
            ttl=args.ttl if writing else None,
        )
        default = Strategy.TOKEN
        overrides: dict[Entity, Strategy] = {}
        if writing:
            for entity, strategy in args.strategy:
                if entity is None:
                    default = strategy
                else:
                    overrides[entity] = strategy

        def transform(text: str) -> str:
            if writing:
                return pseudonymize(text, vault, default=default, strategies=overrides)
            return restore(text, vault, json_strings=args.json_strings)

        source = nullcontext(sys.stdin.buffer) if args.file == "-" else Path(args.file).open("rb")
        with source as stream:
            if args.jsonl:
                for line in stream:
                    line_number += 1
                    value = json.loads(line.decode("utf-8"), parse_constant=_invalid_constant)
                    if not isinstance(value, dict) or not isinstance(value.get("text"), str):
                        raise ValueError("expected an object with a string text field")
                    value["text"] = transform(value["text"])
                    sys.stdout.buffer.write(
                        json.dumps(value, allow_nan=False).encode("ascii") + b"\n"
                    )
                    sys.stdout.buffer.flush()
            else:
                sys.stdout.buffer.write(transform(stream.read().decode("utf-8")).encode("utf-8"))
                sys.stdout.buffer.flush()
    except VaultError as error:
        location = f"line {line_number}: " if line_number else ""
        print(f"velado: {location}{error}", file=sys.stderr)
        return 1
    except (OSError, ValueError, RecursionError):
        detail = (
            f"invalid JSONL or output failure at line {line_number}"
            if line_number
            else "invalid input or output failure"
        )
        print(f"velado: {detail}", file=sys.stderr)
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="velado")
    commands = parser.add_subparsers(dest="command", required=True)
    scan = commands.add_parser("scan", help="find personal data in UTF-8 text")
    scan.add_argument("file", help="input filename, or - for standard input")
    scan.add_argument("--format", choices=("table", "json"), default="table")
    scan.add_argument("--entity", choices=tuple(entity.value for entity in Entity), action="append")
    scan.add_argument("--no-invalid", action="store_true", help="omit failed checksum matches")
    evaluation = commands.add_parser("eval", help="score the bundled synthetic corpus")
    evaluation.add_argument("--check", action="store_true", help="fail below the measured baseline")
    replace = commands.add_parser("pseudonymize", help="replace personal data and save the session")
    recover = commands.add_parser("restore", help="restore pseudonyms from a saved session")
    for command in (replace, recover):
        command.add_argument("file", help="input filename, or - for standard input")
        command.add_argument("--session", required=True, type=_session)
        command.add_argument("--vault-dir", default=Path(".velado"), type=Path)
        command.add_argument(
            "--jsonl", action="store_true", help="transform each object's text field"
        )
    replace.add_argument("--strategy", action="append", type=_strategy, default=[])
    replace.add_argument("--ttl", type=float, help="seconds before a newly created session expires")
    modes = recover.add_mutually_exclusive_group()
    modes.add_argument("--json-strings", dest="json_strings", action="store_true", default=None)
    modes.add_argument("--plain", dest="json_strings", action="store_false")
    args = parser.parse_args(argv)
    if args.command == "eval":
        return _eval(check=args.check)
    return _scan(args) if args.command == "scan" else _transform(args)
