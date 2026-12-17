"""Command line interface."""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from collections.abc import Sequence
from pathlib import Path

from ._version import __version__
from .generator import STYLES, SchemaError, generate


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jsonschema2popo",
        description="Generate plain Python classes from a JSON Schema file.",
    )
    parser.add_argument("schema", help="path of the JSON Schema file, or - for stdin")
    parser.add_argument(
        "-o",
        "--output-file",
        default="model.py",
        metavar="FILE",
        help="path of the generated module, or - for stdout (default: %(default)s)",
    )
    parser.add_argument(
        "-r",
        "--root-name",
        metavar="NAME",
        help="class name of the root object (default: the schema title, or RootObject)",
    )
    parser.add_argument(
        "-s",
        "--snake-case",
        action="store_true",
        help="convert property names to snake_case (the JSON keys do not change)",
    )
    parser.add_argument(
        "-t",
        "--template",
        metavar="FILE",
        help="Jinja template to use instead of the built-in one",
    )
    parser.add_argument(
        "--style",
        choices=STYLES,
        default=STYLES[0],
        help="classes with validating properties, or dataclasses (default: %(default)s)",
    )
    parser.add_argument(
        "--no-formats",
        action="store_true",
        help="keep date-time, date, time and uuid strings as str",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="write nothing: exit with status 1 if the output file is not up to date",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _generate(args: argparse.Namespace) -> int:
    try:
        if args.schema == "-":
            text, source, base_path = sys.stdin.read(), None, None
        else:
            path = Path(args.schema)
            text, source, base_path = path.read_text(encoding="utf-8"), path.name, path
        code = generate(
            json.loads(text),
            root_name=args.root_name,
            snake_case=args.snake_case,
            style=args.style,
            formats=not args.no_formats,
            base_path=base_path,
            source=source,
            template=args.template,
        )
        if args.check:
            output = Path(args.output_file)
            if not output.is_file() or output.read_text(encoding="utf-8") != code:
                print(f"jsonschema2popo: {output} is not up to date", file=sys.stderr)
                return 1
        elif args.output_file == "-":
            sys.stdout.write(code)
        else:
            Path(args.output_file).write_text(code, encoding="utf-8")
    except (OSError, ValueError) as error:  # ValueError: invalid JSON or SchemaError
        kind = "invalid schema: " if isinstance(error, SchemaError) else ""
        print(f"jsonschema2popo: error: {kind}{error}", file=sys.stderr)
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        status = _generate(args)
    for message in dict.fromkeys(str(warning.message) for warning in caught):
        print(f"jsonschema2popo: warning: {message}", file=sys.stderr)
    return status
