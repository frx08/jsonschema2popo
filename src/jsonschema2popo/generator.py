"""Turn a JSON Schema document into the source code of plain Python classes."""

from __future__ import annotations

import json
import warnings
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from .naming import class_name, constant_name, enum_member_name, property_name, unique

TEMPLATE_DIR = Path(__file__).parent / "templates"
DEFAULT_TEMPLATE = TEMPLATE_DIR / "module.py.jinja"
DEFAULT_ROOT_NAME = "RootObject"

_PRIMITIVES = {"string": "str", "integer": "int", "number": "float", "boolean": "bool"}
_SCALARS = (str, int, float, bool)
_MAX_REF_DEPTH = 32
# Names the generated module uses itself: classes and properties must not shadow them.
_RESERVED_CLASS_NAMES = {"Any", "TypeError", "ValueError", "NotImplemented"}
_RESERVED_PROPERTY_NAMES = {"self", "cls", "as_dict", "from_dict"}


class SchemaError(ValueError):
    """The schema cannot be turned into classes."""


@dataclass(frozen=True)
class TypeRef:
    """The Python type of a property.

    ``kind`` is one of ``any``, ``str``, ``int``, ``float``, ``bool``, ``list``, ``dict``,
    ``class`` or ``enum``; ``name`` is set for the last two and ``item`` for typed lists.
    """

    kind: str = "any"
    name: str | None = None
    item: TypeRef | None = None

    @property
    def label(self) -> str:
        return self.name or self.kind

    @property
    def hint(self) -> str:
        if self.kind == "any":
            return "Any"
        if self.kind == "list":
            return f"list[{self.item.hint}]" if self.item else "list[Any]"
        if self.kind == "dict":
            return "dict[str, Any]"
        return self.label

    def names(self, kind: str) -> set[str]:
        """Names of the generated classes or enums this type refers to."""
        found = {self.name} if self.kind == kind and self.name else set()
        return found | (self.item.names(kind) if self.item else set())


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
    key: str  # Python literal of the JSON key
    type: TypeRef
    doc: list[str]
    default: str  # Python literal
    const: str | None  # name of the class constant with the allowed values
    enum_repr: str | None
    hint: str
    setter_hint: str
    setter_lines: list[str]
    dump: str  # expression used by as_dict
    load: str  # expression used by from_dict


@dataclass
class ClassModel:
    name: str
    doc: list[str]
    properties: list[PropertyModel] = field(default_factory=list)

    @property
    def dependencies(self) -> set[str]:
        return set().union(*(prop.type.names("class") for prop in self.properties))


def generate(
    schema: Mapping[str, Any],
    *,
    root_name: str | None = None,
    snake_case: bool = False,
    source: str | None = None,
    template: str | Path | None = None,
) -> str:
    """Return the source code of a Python module with one class per object in ``schema``.

    :param schema: the JSON Schema, already parsed into a dict.
    :param root_name: class name of the root object (default: the schema ``title``,
        or ``RootObject``).
    :param snake_case: convert property names to snake_case; JSON keys are unchanged.
    :param source: name of the schema file, mentioned in the header of the output.
    :param template: path of a Jinja template to use instead of the built-in one.
    :raises SchemaError: if the schema is invalid or describes no object.
    """
    parser = _Parser(schema, root_name=root_name, snake_case=snake_case)
    parser.parse()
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
        enums=list(parser.enums.values()), classes=parser.ordered_classes(), source=source
    )
    return code.rstrip() + "\n"


def _block(lines: list[str], width: int) -> str:
    """Jinja filter: join code lines, indenting all but the first by ``width`` spaces."""
    pad = " " * width
    return "\n".join((pad + line if index and line else line) for index, line in enumerate(lines))


def _docstring(text: Any) -> list[str]:
    if not isinstance(text, str):
        return []
    text = text.replace("\\", "\\\\").replace('"""', '\\"\\"\\"')
    lines = [line.strip() for line in text.strip().splitlines()]
    if not lines:
        return []
    if len(lines) == 1:
        closing = ' """' if lines[0].endswith('"') else '"""'
        return ['"""' + lines[0] + closing]
    return ['"""' + lines[0], *lines[1:], '"""']


def _literal(value: Any) -> str:
    """Python literal of a JSON scalar or of a tuple of them, with double-quoted strings."""
    if isinstance(value, tuple):
        items = ", ".join(_literal(item) for item in value)
        return f"({items},)" if len(value) == 1 else f"({items})"
    return json.dumps(value) if isinstance(value, str) else repr(value)


def _optional(hint: str) -> str:
    return hint if hint == "Any" else f"{hint} | None"


def _invalid(ref: TypeRef, var: str) -> str | None:
    """Expression that is true when ``var`` is not an instance of ``ref``."""
    if ref.kind in ("any", "enum"):
        return None
    if ref.kind == "int":
        return f"not isinstance({var}, int) or isinstance({var}, bool)"
    if ref.kind == "float":
        return f"not isinstance({var}, (int, float)) or isinstance({var}, bool)"
    return f"not isinstance({var}, {ref.label})"


_COERCE = {"enum": "{name}({var})"}
_DUMP = {"class": "{var}.as_dict()", "enum": "{var}.value"}
_LOAD = {"class": "{name}.from_dict({var})"}


def _convert(ref: TypeRef, var: str, leaves: dict[str, str], depth: int = 1) -> str:
    """Expression converting ``var``: ``leaves`` maps a kind to the conversion of one value.

    Lists are converted item by item; values of any other kind are left as they are.
    """
    if ref.kind in leaves:
        return leaves[ref.kind].format(name=ref.name, var=var)
    if ref.kind == "list" and ref.item and any(ref.item.names(kind) for kind in leaves):
        item = "item" if depth == 1 else f"item{depth}"
        return f"[{_convert(ref.item, item, leaves, depth + 1)} for {item} in {var}]"
    return var


def _setter_lines(name: str, ref: TypeRef, const: str | None) -> list[str]:
    checks: list[str] = []
    if condition := _invalid(ref, "value"):
        checks += [f"if {condition}:", f'    raise TypeError("{name} must be {ref.label}")']
    if ref.kind == "list" and ref.item and (condition := _invalid(ref.item, "item")):
        checks += [
            "for item in value:",
            f"    if {condition}:",
            f'        raise TypeError("{name} must contain only {ref.item.label}")',
        ]
    if ref.names("enum"):
        checks.append(f"value = {_convert(ref, 'value', _COERCE)}")
    if const:
        checks += [
            f"if value not in self.{const}:",
            f'    raise ValueError(f"{name} must be one of {{self.{const}}}")',
        ]
    if len(checks) == 2 and checks[0].startswith("if "):  # a single check: no nesting
        condition = checks[0][3:-1]
        if " or " in condition:
            condition = f"({condition})"
        lines = [f"if value is not None and {condition}:", checks[1]]
    elif checks:
        lines = ["if value is not None:", *("    " + line for line in checks)]
    else:
        lines = []
    return [*lines, f"self._{name} = value"]


class _Parser:
    def __init__(self, schema: Any, root_name: str | None, snake_case: bool) -> None:
        if not isinstance(schema, Mapping):
            raise SchemaError("the schema must be a JSON object")
        self.schema = schema
        self.snake_case = snake_case
        self.enums: dict[str, EnumModel] = {}
        self.classes: dict[str, ClassModel] = {}
        self._names = set(_RESERVED_CLASS_NAMES)
        self._pointer_names: dict[str, str] = {}
        self._resolved: dict[str, TypeRef] = {}
        self._resolving: set[str] = set()
        self._root_name = root_name

    def parse(self) -> None:
        pointers = []
        for section in ("definitions", "$defs"):
            definitions = self.schema.get(section)
            if definitions is None:
                continue
            if not isinstance(definitions, Mapping):
                raise SchemaError(f"'{section}' must be a JSON object")
            for name in definitions:
                pointer = f"#/{section}/{_escape(name)}"
                self._pointer_names[pointer] = unique(class_name(name), self._names)
                pointers.append(pointer)
        title = self.schema.get("title")
        root_name = self._root_name or (title if isinstance(title, str) else "")
        self._pointer_names["#"] = unique(
            class_name(root_name, default=DEFAULT_ROOT_NAME), self._names
        )
        for pointer in [*pointers, "#"]:
            self._resolve_pointer(pointer)
        if not self.classes and not self.enums:
            raise SchemaError(
                "nothing to generate: the schema has no object with properties and no enum"
            )

    def ordered_classes(self) -> list[ClassModel]:
        """Classes in schema order, each one after the classes it refers to."""
        ordered: list[ClassModel] = []
        seen: set[str] = set()

        def visit(name: str) -> None:
            if name in seen:
                return
            seen.add(name)
            model = self.classes[name]
            for dependency in sorted(model.dependencies, key=list(self.classes).index):
                visit(dependency)
            ordered.append(model)

        for name in self.classes:
            visit(name)
        return ordered

    # -- references ---------------------------------------------------------------

    def _lookup(self, pointer: str) -> Any:
        node: Any = self.schema
        for token in pointer.split("/")[1:]:
            token = unquote(token).replace("~1", "/").replace("~0", "~")
            if isinstance(node, Mapping) and token in node:
                node = node[token]
            elif isinstance(node, list) and token.isdigit() and int(token) < len(node):
                node = node[int(token)]
            else:
                raise SchemaError(f"unresolvable $ref: {pointer!r}")
        return node

    def _local(self, ref: Any) -> str | None:
        """JSON pointer of a ``$ref`` into this document, or nothing if it points elsewhere."""
        if isinstance(ref, str):
            if ref == "#" or ref.startswith("#/"):
                return ref
            for section in ("definitions", "$defs"):  # a bare definition name
                pointer = f"#/{section}/{_escape(ref)}"
                if pointer in self._pointer_names:
                    return pointer
        warnings.warn(
            f"unsupported $ref {ref!r}: only references inside the same document "
            "are resolved, the value is left untyped",
            stacklevel=2,
        )
        return None

    def _resolve_pointer(self, pointer: str) -> TypeRef:
        if pointer in self._resolved:
            return self._resolved[pointer]
        if pointer in self._resolving:  # definitions that are only aliases of each other
            return ANY
        self._resolving.add(pointer)
        try:
            reserved = pointer in self._pointer_names
            hint = self._pointer_names.get(pointer) or class_name(
                unquote(pointer.rsplit("/", 1)[-1])
            )
            ref = self._type(self._lookup(pointer), hint, reserved=reserved, pointer=pointer)
        finally:
            self._resolving.discard(pointer)
        return self._resolved.setdefault(pointer, ref)

    def _deref(self, schema: Any) -> Any:
        for _ in range(_MAX_REF_DEPTH):
            if not isinstance(schema, Mapping) or "$ref" not in schema:
                return schema
            pointer = self._local(schema["$ref"])
            if pointer is None:
                return {}
            schema = self._lookup(pointer)
        raise SchemaError("circular $ref chain")

    def _flatten(self, schema: Mapping[str, Any], depth: int = 0) -> Mapping[str, Any]:
        """Merge the properties of ``allOf`` members into one object schema."""
        parts = schema.get("allOf")
        own = schema.get("properties") or {}
        if not isinstance(parts, list) or (len(parts) == 1 and not own):
            return schema
        if depth > _MAX_REF_DEPTH:
            raise SchemaError("circular allOf")
        properties: dict[str, Any] = {}
        for part in parts:
            part = self._deref(part)
            if isinstance(part, Mapping):
                properties.update(self._flatten(part, depth + 1).get("properties") or {})
        if not properties and not own:
            return schema
        properties.update(own)
        merged = {key: value for key, value in schema.items() if key != "allOf"}
        merged.update(type="object", properties=properties)
        return merged

    # -- types --------------------------------------------------------------------

    def _type(
        self, schema: Any, hint: str, *, reserved: bool = False, pointer: str | None = None
    ) -> TypeRef:
        """Type of ``schema``; ``hint`` names the class or enum it may need."""
        if not isinstance(schema, Mapping):
            return ANY
        if "$ref" in schema:
            target = self._local(schema["$ref"])
            return self._resolve_pointer(target) if target else ANY
        schema = self._flatten(schema)
        described = any(key in schema for key in ("type", "properties", "items", "enum"))
        for combinator in ("allOf", "anyOf", "oneOf"):
            options = schema.get(combinator)
            if described or not isinstance(options, list):
                continue
            options = [option for option in options if not _is_null(option)]
            if len(options) != 1:
                return ANY
            return self._type(options[0], hint, reserved=reserved, pointer=pointer)

        values = _enum_values(schema)
        if values and pointer:  # a named enum: generate an enum.Enum class
            return self._enum(schema, values, hint, reserved)
        kind = _json_type(schema, values)
        if kind == "object":
            properties = schema.get("properties")
            if isinstance(properties, Mapping) and properties:
                return self._object(schema, properties, hint, reserved, pointer)
            return TypeRef("dict")
        if kind == "array":
            items = schema.get("items")
            if isinstance(items, list) and len(items) == 1:
                items = items[0]
            item = self._type(items, hint + "Item") if isinstance(items, Mapping) else ANY
            return TypeRef("list", item=None if item == ANY else item)
        if kind in _PRIMITIVES:
            return TypeRef(_PRIMITIVES[kind])
        return ANY

    def _name(self, hint: str, reserved: bool) -> str:
        return hint if reserved else unique(hint, self._names)

    def _enum(
        self, schema: Mapping[str, Any], values: list[Any], hint: str, reserved: bool
    ) -> TypeRef:
        model = EnumModel(self._name(hint, reserved), _docstring(schema.get("description")))
        used: set[str] = set()
        for value in values:
            name = unique(enum_member_name(value), used)
            model.members.append(EnumMember(name, _literal(value)))
        model.values = values
        self.enums[model.name] = model
        return TypeRef("enum", model.name)

    def _object(
        self,
        schema: Mapping[str, Any],
        properties: Mapping[str, Any],
        hint: str,
        reserved: bool,
        pointer: str | None,
    ) -> TypeRef:
        model = ClassModel(self._name(hint, reserved), _docstring(schema.get("description")))
        ref = TypeRef("class", model.name)
        # Registered before its properties are parsed, so that recursive schemas resolve.
        self.classes[model.name] = model
        if pointer:
            self._resolved[pointer] = ref
        used = set(_RESERVED_PROPERTY_NAMES)
        for key, subschema in properties.items():
            name = unique(property_name(key, self.snake_case), used)
            model.properties.append(self._property(model, name, key, subschema, used))
        return ref

    def _property(
        self, owner: ClassModel, name: str, key: str, schema: Any, used: set[str]
    ) -> PropertyModel:
        if not isinstance(schema, Mapping):
            schema = {}
        ref = self._type(schema, owner.name + class_name(key, default="Field"))
        values = _enum_values(schema) if ref.kind in ("any", *_PRIMITIVES.values()) else []
        const = unique(constant_name(name), used) if values else None
        accessor = f"self._{name}"
        literal = _literal(key)
        return PropertyModel(
            name=name,
            key=literal,
            type=ref,
            doc=_docstring(schema.get("description")),
            default=self._default(schema, ref, values),
            const=const,
            enum_repr=_literal(tuple(values)) if values else None,
            hint=_optional(ref.hint),
            setter_hint=_optional(self._setter_hint(ref)),
            setter_lines=_setter_lines(name, ref, const),
            dump=_convert(ref, accessor, _DUMP),
            load=_convert(ref, f"data[{literal}]", _LOAD),
        )

    def _default(self, schema: Mapping[str, Any], ref: TypeRef, values: list[Any]) -> str:
        """Python literal of the schema default, or ``None`` if it does not fit the type."""
        default = schema.get("default")
        if not isinstance(default, _SCALARS):
            return "None"
        if values and default not in values:
            return "None"
        is_bool = isinstance(default, bool)
        fits = {
            "any": True,
            "str": isinstance(default, str),
            "int": isinstance(default, int) and not is_bool,
            "float": isinstance(default, (int, float)) and not is_bool,
            "bool": is_bool,
            "enum": ref.name in self.enums and default in self.enums[ref.name].values,
        }
        return _literal(default) if fits.get(ref.kind, False) else "None"

    def _setter_hint(self, ref: TypeRef) -> str:
        """Like ``ref.hint``, but enum-typed properties also accept the raw JSON values."""
        if ref.kind == "enum" and ref.name in self.enums:
            raw = {type(value).__name__: None for value in self.enums[ref.name].values}
            return " | ".join([ref.name, *raw])
        if ref.kind == "list" and ref.item:
            return f"list[{self._setter_hint(ref.item)}]"
        return ref.hint


def _escape(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def _is_null(schema: Any) -> bool:
    return isinstance(schema, Mapping) and schema.get("type") == "null"


def _enum_values(schema: Mapping[str, Any]) -> list[Any]:
    """Non-null scalar values of the ``enum`` keyword, or nothing if there are others."""
    values = schema.get("enum")
    if not isinstance(values, list):
        return []
    values = [value for value in values if value is not None]
    return values if all(isinstance(value, _SCALARS) for value in values) else []


def _json_type(schema: Mapping[str, Any], values: list[Any]) -> str | None:
    kind = schema.get("type")
    if isinstance(kind, list):
        kinds = [item for item in kind if item != "null"]
        kind = kinds[0] if len(kinds) == 1 else None
    if isinstance(kind, str):
        return kind
    if "properties" in schema:
        return "object"
    if "items" in schema or "prefixItems" in schema:
        return "array"
    if values and all(isinstance(value, str) for value in values):
        return "string"
    return None
