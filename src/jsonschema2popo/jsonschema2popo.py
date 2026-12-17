"""The 0.x interface, kept so that existing scripts keep working.

New code should call :func:`jsonschema2popo.generate`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import IO, Any

from .cli import main
from .generator import generate

__all__ = ["JsonSchema2Popo", "main"]


class JsonSchema2Popo:
    """Converts a JSON Schema to Plain Old Python Object classes."""

    def __init__(self, **options: Any) -> None:
        self.options = options
        self.code = ""

    def load(self, json_schema_file: IO[str]) -> None:
        self.process(json.load(json_schema_file))

    def process(self, json_schema: dict[str, Any]) -> None:
        self.code = generate(json_schema, **self.options)

    def write_file(self, file: str | Path | IO[str]) -> None:
        if isinstance(file, (str, Path)):
            Path(file).write_text(self.code, encoding="utf-8")
        else:
            file.write(self.code)
