"""What the parser hands to the template: types, enums and classes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class SchemaError(ValueError):
    """The schema cannot be turned into classes."""


@dataclass(frozen=True)
class TypeRef:
    """The Python type of a value.

    ``kind`` is one of ``any``, ``str``, ``int``, ``float``, ``bool``, ``list``, ``dict``,
    ``class``, ``enum``, ``format`` (a date, time or UUID) or ``union``. ``name`` is the
    class of the last three kinds but ``union``, ``item`` the type of the items of a list
    or of the values of a dict, ``options`` the members of a union.
    """

    kind: str = "any"
    name: str | None = None
    item: TypeRef | None = None
    options: tuple[TypeRef, ...] = ()

    @property
    def label(self) -> str:
        """How error messages call the type."""
        if self.kind == "union":
            return " | ".join(option.label for option in self.options)
        return self.name or self.kind

    @property
    def hint(self) -> str:
        if self.kind == "any":
            return "Any"
        if self.kind == "list":
            return f"list[{self.item.hint if self.item else 'Any'}]"
        if self.kind == "dict":
            return f"dict[str, {self.item.hint if self.item else 'Any'}]"
        if self.kind == "union":
            return " | ".join(option.hint for option in self.options)
        return self.label

    @property
    def classes(self) -> list[str]:
        """Names of the generated classes a value of this type can hold."""
        found = [self.name] if self.kind == "class" and self.name else []
        for part in (self.item, *self.options):
            found += [name for name in (part.classes if part else []) if name not in found]
        return found

    @property
    def coerced(self) -> bool:
        """Whether setting a value converts it: raw enum values, text of dates and UUIDs."""
        return self.kind in ("enum", "format") or bool(self.item and self.item.coerced)


ANY = TypeRef()


@dataclass
class EnumMember:
    name: str
    value: str  # Python literal


@dataclass
class EnumModel:
    name: str
    doc: list[str]
    members: list[EnumMember] = field(default_factory=list)
    values: list[Any] = field(default_factory=list)


@dataclass
class PropertyModel:
    name: str  # Python attribute name
    key: str | None  # JSON key; None for the dict of additional properties
    type: TypeRef
    doc: list[str]
    hint: str  # type of the attribute
    setter_hint: str  # what can be assigned: also the raw form of enums and dates
    default: str  # Python literal, or a field() call in dataclasses
    init: str  # value the constructor assigns
    setter: list[str] = field(default_factory=list)  # body of the setter


@dataclass
class ClassModel:
    name: str
    doc: list[str]
    properties: list[PropertyModel] = field(default_factory=list)
    extras: PropertyModel | None = None  # dict of the additional properties, if allowed
    required: list[str] = field(default_factory=list)
    constants: list[list[str]] = field(default_factory=list)
    # Bodies of the methods, as lines of code.
    check: list[str] = field(default_factory=list)  # dataclasses: __post_init__
    as_dict: list[str] = field(default_factory=list)
    from_dict: list[str] = field(default_factory=list)
    validate: list[str] = field(default_factory=list)

    @property
    def fields(self) -> list[PropertyModel]:
        return [*self.properties, *([self.extras] if self.extras else [])]

    @property
    def dependencies(self) -> list[str]:
        found: list[str] = []
        for prop in self.fields:
            found += [name for name in prop.type.classes if name not in found]
        return found
