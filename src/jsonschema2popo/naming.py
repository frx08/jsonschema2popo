"""Turn arbitrary JSON Schema names into valid Python identifiers."""

from __future__ import annotations

import keyword
import re
import unicodedata

_WORD = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")
_SEPARATORS = re.compile(r"[^0-9A-Za-z]+")
# Names the body of a generated class uses, as decorators or in type hints:
# a property called like one of them would shadow it.
_SHADOWED = {
    "property", "classmethod", "dataclasses",
    "str", "int", "float", "bool", "list", "dict", "Any",
}  # fmt: skip


def _ascii(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def words(text: str) -> list[str]:
    """Split ``text`` on separators and camelCase boundaries."""
    return _WORD.findall(_ascii(text))


def class_name(text: str, default: str = "Model") -> str:
    """``brandData`` -> ``BrandData``, ``my-type`` -> ``MyType``."""
    parts = [part for part in _SEPARATORS.split(_ascii(text)) if part]
    name = "".join(part[0].upper() + part[1:] for part in parts) or default
    if name[0].isdigit():
        name = default + name
    if keyword.iskeyword(name):
        name += "_"
    return name


def property_name(text: str, snake_case: bool = False) -> str:
    """Make a valid attribute name, optionally converting it to snake_case."""
    if snake_case:
        name = "_".join(word.lower() for word in words(text))
    else:
        name = _SEPARATORS.sub("_", _ascii(text)).strip("_")
    if not name:
        name = "field"
    if name[0].isdigit():
        name = "field_" + name
    if keyword.iskeyword(name) or name in _SHADOWED:
        name += "_"
    return name


def enum_member_name(value: object) -> str:
    """``"tipRack"`` -> ``TIP_RACK``, ``"_x_"`` -> ``X``, ``3`` -> ``VALUE_3``."""
    if isinstance(value, str):
        name = "_".join(word.upper() for word in words(value)) or "EMPTY"
        return "VALUE_" + name if name[0].isdigit() else name
    text = repr(value)
    sign = "MINUS_" if text.startswith("-") else ""
    return "VALUE_" + sign + "_".join(words(text)).upper()


def constant_name(name: str) -> str:
    """Name of the class constant holding the allowed values of a property."""
    return "_".join(word.upper() for word in words(name)) + "_VALUES"


def unique(name: str, used: set[str]) -> str:
    """Return ``name``, suffixed with a counter if it is already in ``used``."""
    candidate, counter = name, 2
    while candidate in used:
        candidate = f"{name}_{counter}"
        counter += 1
    used.add(candidate)
    return candidate
