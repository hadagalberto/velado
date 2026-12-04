import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from ._detection import detect
from ._types import Entity


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="velado")
    commands = parser.add_subparsers(dest="command", required=True)
    scan = commands.add_parser("scan", help="find personal data in UTF-8 text")
    scan.add_argument("file", help="input filename, or - for standard input")
    scan.add_argument("--format", choices=("table", "json"), default="table")
    scan.add_argument("--entity", choices=tuple(entity.value for entity in Entity), action="append")
    scan.add_argument("--no-invalid", action="store_true", help="omit failed checksum matches")
    args = parser.parse_args(argv)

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
