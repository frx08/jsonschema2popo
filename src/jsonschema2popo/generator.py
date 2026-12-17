"""Turn a JSON Schema document into the source code of plain Python classes."""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from .codegen import HELPERS
from .model import SchemaError
from .parser import STYLES, Parser

__all__ = ["STYLES", "SchemaError", "generate"]

TEMPLATE_DIR = Path(__file__).parent / "templates"
DEFAULT_TEMPLATE = TEMPLATE_DIR / "module.py.jinja"


def generate(
    schema: Mapping[str, Any],
    *,
    root_name: str | None = None,
    snake_case: bool = False,
    style: str = "classes",
    formats: bool = True,
    base_path: str | Path | None = None,
    source: str | None = None,
    template: str | Path | None = None,
) -> str:
    """Return the source code of a Python module with one class per object in ``schema``.

    :param schema: the JSON Schema, already parsed into a dict.
    :param root_name: class name of the root object (default: the schema ``title``,
        or ``RootObject``).
    :param snake_case: convert property names to snake_case; JSON keys are unchanged.
    :param style: ``"classes"`` for classes with validating properties, ``"dataclasses"``
        for dataclasses that are checked when created and by ``validate()``.
    :param formats: turn strings with the format ``date-time``, ``date``, ``time`` or
        ``uuid`` into ``datetime`` and ``UUID`` objects.
    :param base_path: path of the schema file; ``$ref`` to other files are resolved
        from its directory.
    :param source: name of the schema file, mentioned in the header of the output.
    :param template: path of a Jinja template to use instead of the built-in one.
    :raises SchemaError: if the schema is invalid or describes no object.
    """
    parser = Parser(
        schema,
        root_name=root_name,
        snake_case=snake_case,
        style=style,
        formats=formats,
        base_path=base_path,
    )
    parser.parse()
    classes = parser.ordered_classes()
    blocks = [
        lines
        for model in classes
        for lines in (
            model.check,
            model.as_dict,
            model.from_dict,
            model.validate,
            *(prop.setter for prop in model.fields),
        )
    ]
    body = "\n".join(line for lines in blocks for line in lines)
    modules = dict(parser.modules)
    if parser.enums:
        modules["enum"] = "enum"
    if classes and parser.dataclasses:
        modules["dataclasses"] = "dataclasses"
    imports = [
        f"import {name}" if name == alias else f"import {name} as {alias}"
        for name, alias in sorted(modules.items())
    ]
    if classes:
        imports.append("from typing import Any")

    template_path = Path(template) if template else DEFAULT_TEMPLATE
    environment = Environment(
        loader=FileSystemLoader(template_path.parent),
        trim_blocks=True,
        lstrip_blocks=True,
        undefined=StrictUndefined,
        autoescape=False,  # the output is Python source, not markup
    )
    environment.filters["block"] = _block
    if source and (not source.isprintable() or set(source) & set('"\\')):
        source = None  # it would not fit in the docstring of the module
    code = environment.get_template(template_path.name).render(
        enums=list(parser.enums.values()),
        classes=classes,
        imports=imports,
        helpers=[text for name, text in HELPERS.items() if re.search(rf"\b{name}\b", body)],
        dataclasses=parser.dataclasses,
        source=source,
    )
    return code.rstrip() + "\n"


def _block(lines: list[str], width: int) -> str:
    """Jinja filter: join code lines, indenting all but the first by ``width`` spaces."""
    pad = " " * width
    return "\n".join((pad + line if index and line else line) for index, line in enumerate(lines))
