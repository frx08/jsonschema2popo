"""Read a JSON Schema document into the enums and classes to generate."""

from __future__ import annotations

import json
import os
import warnings
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from .codegen import (
    Code,
    Scope,
    Wrap,
    assign,
    check,
    code,
    coerce,
    collection,
    dump,
    guarded,
    indent,
    literal,
    load_block,
    render,
    required_check,
    unknown_check,
    values_check,
    walk,
)
from .model import ANY, ClassModel, EnumMember, EnumModel, PropertyModel, SchemaError, TypeRef
from .naming import class_name, constant_name, enum_member_name, property_name, unique

DEFAULT_ROOT_NAME = "RootObject"
STYLES = ("classes", "dataclasses")

_PRIMITIVES = {"string": "str", "integer": "int", "number": "float", "boolean": "bool"}
_CONTAINERS = {"array": "list", "object": "dict"}
# Formats of strings that become objects: module and class.
_FORMATS = {
    "date-time": ("datetime", "datetime"),
    "date": ("datetime", "date"),
    "time": ("datetime", "time"),
    "uuid": ("uuid", "UUID"),
}
_SCALARS = (str, int, float, bool)
_MAX_REF_DEPTH = 32
# Names the generated module uses itself: classes and properties must not shadow them.
_RESERVED_CLASS_NAMES = {"Any", "TypeError", "ValueError", "NotImplemented"}
_RESERVED_PROPERTY_NAMES = {"self", "cls", "as_dict", "from_dict", "validate"}
_EXTRAS = "additional_properties"


class Parser:
    def __init__(
        self,
        schema: Any,
        *,
        root_name: str | None = None,
        snake_case: bool = False,
        style: str = "classes",
        formats: bool = True,
        base_path: str | Path | None = None,
    ) -> None:
        if not isinstance(schema, Mapping):
            raise SchemaError("the schema must be a JSON object")
        if style not in STYLES:
            raise ValueError(f"style must be one of {STYLES}, not {style!r}")
        self.schema = schema
        self.snake_case = snake_case
        self.dataclasses = style == "dataclasses"
        self.formats = formats
        self.enums: dict[str, EnumModel] = {}
        self.classes: dict[str, ClassModel] = {}
        self.modules: dict[str, str] = {}  # modules the generated code imports: name -> alias
        self._base_file = os.path.abspath(base_path) if base_path else None
        self._base_dir = os.path.dirname(self._base_file) if self._base_file else None
        self._documents: dict[str, Any] = {"": schema}
        self._names = set(_RESERVED_CLASS_NAMES)
        self._pointer_names: dict[str, str] = {}
        self._resolved: dict[str, TypeRef] = {}
        self._resolving: set[str] = set()
        self._root_name = root_name
        # A property called like a module the code imports gets the module out of its way.
        keys = {property_name(key, snake_case) for key in _keys(schema)}
        self._aliases = {
            name: f"_{name}" if name in keys else name for name in ("datetime", "uuid")
        }
        self._reserved = set(_RESERVED_PROPERTY_NAMES) | set(self._aliases.values())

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

    def _document(self, path: str) -> Any:
        if path not in self._documents:
            try:
                with open(path, encoding="utf-8") as file:
                    document = json.load(file)
            except (OSError, ValueError) as error:
                raise SchemaError(f"cannot read {path}: {error}") from None
            self._documents[path] = _absolute_refs(document, path)
        return self._documents[path]

    def _lookup(self, pointer: str) -> Any:
        path, _, fragment = pointer.partition("#")
        node: Any = self._document(path)
        for token in fragment.split("/")[1:]:
            token = unquote(token).replace("~1", "/").replace("~0", "~")
            if isinstance(node, Mapping) and token in node:
                node = node[token]
            elif isinstance(node, list) and token.isdigit() and int(token) < len(node):
                node = node[int(token)]
            else:
                raise SchemaError(f"unresolvable $ref: {pointer!r}")
        return node

    def _target(self, ref: Any) -> str | None:
        """Where a ``$ref`` points: ``file#/json/pointer``, the file being empty for the schema."""
        if isinstance(ref, str):
            path, _, fragment = ref.partition("#")
            is_pointer = fragment == "" or fragment.startswith("/")
            if not path and "#" in ref and is_pointer:
                return f"#{fragment}"
            for section in ("definitions", "$defs"):  # a bare definition name
                pointer = f"#/{section}/{_escape(ref)}"
                if pointer in self._pointer_names:
                    return pointer
            if path and "://" not in path and is_pointer:
                path = unquote(path)
                if self._base_dir or os.path.isabs(path):
                    path = os.path.normpath(os.path.join(self._base_dir or "", path))
                    if path == self._base_file:  # another file referring back to the schema
                        return f"#{fragment}"
                    if os.path.isfile(path):
                        return f"{path}#{fragment}"
        warnings.warn(
            f"unsupported $ref {ref!r}: only references inside the schema and to "
            "existing files are resolved, the value is left untyped",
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
            path, _, fragment = pointer.partition("#")
            hint = self._pointer_names.get(pointer) or class_name(
                unquote(fragment.rsplit("/", 1)[-1]) or Path(path).stem
            )
            ref = self._type(self._lookup(pointer), hint, reserved=reserved, pointer=pointer)
        finally:
            self._resolving.discard(pointer)
        return self._resolved.setdefault(pointer, ref)

    def _deref(self, schema: Any) -> Any:
        for _ in range(_MAX_REF_DEPTH):
            if not isinstance(schema, Mapping) or "$ref" not in schema:
                return schema
            pointer = self._target(schema["$ref"])
            if pointer is None:
                return {}
            schema = self._lookup(pointer)
        raise SchemaError("circular $ref chain")

    def _flatten(self, schema: Mapping[str, Any], depth: int = 0) -> Mapping[str, Any]:
        """Merge the properties of ``allOf`` members into one object schema."""
        parts = schema.get("allOf")
        own = _mapping(schema.get("properties"))
        if not isinstance(parts, list) or (len(parts) == 1 and not own):
            return schema
        if depth > _MAX_REF_DEPTH:
            raise SchemaError("circular allOf")
        properties: dict[str, Any] = {}
        required: list[Any] = []
        for part in parts:
            part = self._deref(part)
            if isinstance(part, Mapping):
                part = self._flatten(part, depth + 1)
                properties.update(_mapping(part.get("properties")))
                required += _list(part.get("required"))
        if not properties and not own:
            return schema
        properties.update(own)
        merged = {key: value for key, value in schema.items() if key != "allOf"}
        merged.update(
            type="object",
            properties=properties,
            required=required + _list(schema.get("required")),
        )
        return merged

    # -- types --------------------------------------------------------------------

    def _type(
        self, schema: Any, hint: str, *, reserved: bool = False, pointer: str | None = None
    ) -> TypeRef:
        """Type of ``schema``; ``hint`` names the class or enum it may need."""
        if not isinstance(schema, Mapping):
            return ANY
        if "$ref" in schema:
            target = self._target(schema["$ref"])
            return self._resolve_pointer(target) if target else ANY
        schema = self._flatten(schema)
        described = any(key in schema for key in ("type", "properties", "items", "enum"))
        for combinator in ("allOf", "anyOf", "oneOf"):
            options = schema.get(combinator)
            if described or not isinstance(options, list):
                continue
            options = [option for option in options if not _is_null(option)]
            if len(options) == 1:
                return self._type(options[0], hint, reserved=reserved, pointer=pointer)
            if combinator == "allOf":
                return ANY
            return self._union(
                [self._type(o, f"{hint}Option{n}") for n, o in enumerate(options, 1)]
            )

        values = _enum_values(schema)
        if values and pointer:  # a named enum: generate an enum.Enum class
            return self._enum(schema, values, hint, reserved)
        kinds = _json_types(schema, values)
        if len(kinds) > 1:
            names = [_PRIMITIVES.get(kind) or _CONTAINERS.get(kind) for kind in kinds]
            return self._union([TypeRef(name) if name else ANY for name in names])
        kind = kinds[0] if kinds else None
        if kind == "object":
            properties = schema.get("properties")
            if isinstance(properties, Mapping) and properties:
                return self._object(schema, properties, hint, reserved, pointer)
            return TypeRef(
                "dict", item=self._item(schema.get("additionalProperties"), hint + "Value")
            )
        if kind == "array":
            items = schema.get("items")
            if isinstance(items, list) and len(items) == 1:
                items = items[0]
            return TypeRef("list", item=self._item(items, hint + "Item"))
        form = schema.get("format")
        if kind == "string" and self.formats and not values and form in tuple(_FORMATS):
            module, name = _FORMATS[form]
            self.modules[module] = self._aliases[module]
            return TypeRef("format", f"{self._aliases[module]}.{name}")
        if kind in _PRIMITIVES:
            return TypeRef(_PRIMITIVES[kind])
        return ANY

    def _item(self, schema: Any, hint: str) -> TypeRef | None:
        """Type of the items of a list or of the values of a dict, if the schema gives one."""
        item = self._type(schema, hint) if isinstance(schema, Mapping) and schema else ANY
        return None if item == ANY else item

    def _union(self, options: list[TypeRef]) -> TypeRef:
        """A value of one of several types.

        Only the outer type of each option is checked, and nothing is converted but
        dicts into classes, so a union with an enum is left untyped.
        """
        members: list[TypeRef] = []
        for option in options:
            for member in option.options if option.kind == "union" else (option,):
                if member.kind in ("any", "enum"):
                    return ANY
                if member.kind == "format":
                    member = TypeRef("str")
                elif member.kind in ("list", "dict"):
                    member = TypeRef(member.kind)
                if member not in members:
                    members.append(member)
        if len(members) == 1:
            return members[0]
        return TypeRef("union", options=tuple(members)) if members else ANY

    def _name(self, hint: str, reserved: bool) -> str:
        return hint if reserved else unique(hint, self._names)

    def _enum(
        self, schema: Mapping[str, Any], values: list[Any], hint: str, reserved: bool
    ) -> TypeRef:
        model = EnumModel(self._name(hint, reserved), docstring(schema.get("description")))
        used: set[str] = set()
        for value in values:
            name = unique(enum_member_name(value), used)
            model.members.append(EnumMember(name, literal(value)))
        model.values = values
        self.enums[model.name] = model
        return TypeRef("enum", model.name)

    # -- classes ------------------------------------------------------------------

    def _object(
        self,
        schema: Mapping[str, Any],
        properties: Mapping[str, Any],
        hint: str,
        reserved: bool,
        pointer: str | None,
    ) -> TypeRef:
        model = ClassModel(self._name(hint, reserved), docstring(schema.get("description")))
        ref = TypeRef("class", model.name)
        # Registered before its properties are parsed, so that recursive schemas resolve.
        self.classes[model.name] = model
        if pointer:
            self._resolved[pointer] = ref
        used = set(self._reserved)
        names = {}
        for key in properties:
            name = property_name(key, self.snake_case)
            # A property called like a class would hide the class in the type hints.
            names[key] = unique(f"{name}_" if name in self._names else name, used)
        nested: Code = []
        # Names of the loop variables of __post_init__ and of validate.
        checked: Scope = {}
        walked: Scope = {}
        for key, subschema in properties.items():
            prop = self._property(model, names[key], key, subschema, used, checked)
            model.properties.append(prop)
            accessor = self._accessor(prop.name)
            if block := walk(prop.type, accessor, prop.name, scope=walked):
                nested += code(f"if {accessor} is not None:") + indent(block)
        required = [key for key in _list(schema.get("required")) if isinstance(key, str)]
        model.required = [names[key] for key in dict.fromkeys(required) if key in names]

        additional = schema.get("additionalProperties", True)
        closed = additional is False and not schema.get("patternProperties")
        if not closed:
            name = unique(_EXTRAS, used)
            extras = TypeRef("dict", item=self._item(additional, model.name + "Value"))
            model.extras = self._extras(model, name, extras, checked)
            nested += walk(extras, self._accessor(name), name, scope=walked)
        self._methods(model, list(properties), closed, nested)
        return ref

    def _accessor(self, name: str) -> str:
        return f"self.{name}" if self.dataclasses else f"self._{name}"

    def _property(
        self, owner: ClassModel, name: str, key: str, schema: Any, used: set[str], scope: Scope
    ) -> PropertyModel:
        if not isinstance(schema, Mapping):
            schema = {}
        ref = self._type(schema, owner.name + class_name(key, default="Field"))
        values = _enum_values(schema) if ref.kind in ("any", *_PRIMITIVES.values()) else []
        accessor = self._accessor(name)
        var = accessor if self.dataclasses else "value"
        body = check(ref, var, name, scope=scope if self.dataclasses else None)
        if values:
            constant = unique(constant_name(name), used)
            owner.constants.append(render(code(collection(f"{constant} = ", values, "()")), 4))
            body += values_check(var, name, constant)
        setter: list[str] = []
        if self.dataclasses:
            if ref.coerced:
                body += code(assign(accessor, coerce(ref, accessor)))
            owner.check += render(guarded(accessor, body), 8)
        else:
            converted = f"None if value is None else {coerce(ref, 'value')}"
            final = f"{accessor} = {converted if ref.coerced else 'value'}"
            setter = render(guarded("value", body) + code(final), 8)

        owner.as_dict += render(
            code(f"if {accessor} is not None:")
            + indent(code(assign(f"data[{literal(key)}]", dump(ref, accessor)))),
            8,
        )
        owner.from_dict += render(
            code(f"if (value := data.get({literal(key)})) is not None:")
            + indent(load_block(ref, f"obj.{name}", name)),
            8,
        )
        return PropertyModel(
            name=name,
            key=key,
            type=ref,
            doc=docstring(schema.get("description")),
            hint=_optional(ref.hint),
            setter_hint=_optional(self._setter_hint(ref)),
            default=self._default(schema, ref, values),
            init=name,
            setter=setter,
        )

    def _extras(self, owner: ClassModel, name: str, ref: TypeRef, scope: Scope) -> PropertyModel:
        """The dict of the properties that the schema allows but does not name."""
        accessor = self._accessor(name)
        setter: list[str] = []
        if self.dataclasses:
            body = check(ref, accessor, name, scope=scope)
            if ref.coerced:
                body += code(assign(accessor, coerce(ref, accessor)))
            owner.check += render(body, 8)
        else:
            body = check(ref, "value", name) + code(assign(accessor, coerce(ref, "value")))
            setter = render(body, 8)
        return PropertyModel(
            name=name,
            key=None,
            type=ref,
            doc=['"""Properties that the schema allows but does not name."""'],
            hint=ref.hint,
            setter_hint=self._setter_hint(ref),
            default="dataclasses.field(default_factory=dict)" if self.dataclasses else "None",
            init=f"{name} or {{}}",
            setter=setter,
        )

    def _methods(self, model: ClassModel, keys: list[str], closed: bool, nested: Code) -> None:
        """Complete the bodies of ``as_dict``, ``from_dict`` and ``validate``."""
        extras = model.extras
        head: str | Wrap = "data: dict[str, Any] = {}"
        if extras:
            accessor = self._accessor(extras.name)
            copied = dump(extras.type, accessor)
            head = assign(
                "data: dict[str, Any]", f"dict({accessor})" if copied == accessor else copied
            )
        model.as_dict = [*render(code(head), 8), *model.as_dict]

        before = code(
            "if not isinstance(data, dict):",
            '    raise TypeError(f"expected an object, not {type(data).__name__}")',
            "obj = cls()",
        )
        after = code(collection("known = ", keys, "{}"))
        if closed:
            after += unknown_check(model.name)
        elif extras:
            rest = "{key: item for key, item in data.items() if key not in known}"
            if extras.type.classes:
                after += code(f"value = {rest}")
                after += load_block(extras.type, f"obj.{extras.name}", extras.name)
            else:
                after += code(assign(f"obj.{extras.name}", rest))
        after += required_check("obj", model.required)
        check_types = code("self.__post_init__()") if model.check else []
        if self.dataclasses:
            after += code("obj.__post_init__()") if model.check else []
        else:
            check_types = code(
                "for name in list(vars(self)):",
                "    setattr(self, name[1:], getattr(self, name))",
            )
        model.from_dict = [*render(before, 8), *model.from_dict, *render(after, 8)]
        model.validate = render(required_check("self", model.required) + check_types + nested, 8)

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
        if self.dataclasses and ref.kind == "enum" and fits["enum"]:
            members = self.enums[str(ref.name)]
            return f"{ref.name}.{members.members[members.values.index(default)].name}"
        return literal(default) if fits.get(ref.kind, False) else "None"

    def _setter_hint(self, ref: TypeRef) -> str:
        """Like ``ref.hint``, but enums, dates and UUIDs can also be set as raw JSON values."""
        if self.dataclasses:
            return ref.hint
        if ref.kind == "enum" and ref.name in self.enums:
            raw = {type(value).__name__: None for value in self.enums[ref.name].values}
            return " | ".join([ref.name, *raw])
        if ref.kind == "format":
            return f"{ref.name} | str"
        if ref.kind in ("list", "dict") and ref.item:
            inner = self._setter_hint(ref.item)
            return f"list[{inner}]" if ref.kind == "list" else f"dict[str, {inner}]"
        return ref.hint


def docstring(text: Any) -> list[str]:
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


def _optional(hint: str) -> str:
    return hint if hint == "Any" else f"{hint} | None"


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _escape(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def _is_null(schema: Any) -> bool:
    return isinstance(schema, Mapping) and schema.get("type") == "null"


def _keys(node: Any) -> set[str]:
    """Every key of every object in a JSON document."""
    if isinstance(node, Mapping):
        return set(node).union(*(_keys(value) for value in node.values()))
    if isinstance(node, list):
        return set().union(*(_keys(value) for value in node))
    return set()


def _absolute_refs(node: Any, path: str) -> Any:
    """Copy of the document at ``path`` whose references do not depend on where they are."""
    if isinstance(node, list):
        return [_absolute_refs(value, path) for value in node]
    if not isinstance(node, Mapping):
        return node
    copy = {key: _absolute_refs(value, path) for key, value in node.items()}
    ref = copy.get("$ref")
    if isinstance(ref, str) and "://" not in ref:
        target, _, fragment = ref.partition("#")
        if target:
            target = os.path.normpath(os.path.join(os.path.dirname(path), unquote(target)))
        copy["$ref"] = f"{target or path}#{fragment}"
    return copy


def _enum_values(schema: Mapping[str, Any]) -> list[Any]:
    """Non-null scalar values of the ``enum`` keyword, or nothing if there are others."""
    values = schema.get("enum")
    if not isinstance(values, list):
        return []
    values = [value for value in values if value is not None]
    return values if all(isinstance(value, _SCALARS) for value in values) else []


def _json_types(schema: Mapping[str, Any], values: list[Any]) -> list[str]:
    """The JSON types the schema allows, ``null`` aside."""
    kind = schema.get("type")
    if isinstance(kind, list):
        return [item for item in kind if isinstance(item, str) and item != "null"]
    if isinstance(kind, str):
        return [kind]
    if "properties" in schema:
        return ["object"]
    if "items" in schema or "prefixItems" in schema:
        return ["array"]
    if values and all(isinstance(value, str) for value in values):
        return ["string"]
    return []
