"""Build the lines of code of the generated classes.

Code is first a list of ``(depth, item)`` pairs, where ``item`` is a line or a
:class:`Wrap`, a line that can be split if it is too long. :func:`render` turns it
into text once the indentation is known.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from .model import TypeRef

LINE_LENGTH = 100


@dataclass(frozen=True)
class Wrap:
    """``head + parts + tail``, written the way Black would split it if it is too long."""

    head: str
    parts: tuple[str, ...]
    tail: str
    sep: str = ", "
    comma: bool = True  # trailing comma when there is one part per line
    single: str | None = None  # the line when it fits, if it is not head + parts + tail


Code = list[tuple[int, "str | Wrap"]]


def code(*items: str | Wrap) -> Code:
    return [(0, item) for item in items]


def indent(block: Code) -> Code:
    return [(depth + 1, item) for depth, item in block]


def render(block: Code, base: int) -> list[str]:
    """Lines of ``block``, indented by ``base`` spaces."""
    lines: list[str] = []
    for depth, item in block:
        pad = " " * (base + 4 * depth)
        if isinstance(item, str):
            lines.append(pad + item)
            continue
        body = item.sep.join(item.parts)
        single = pad + (item.single or item.head + body + item.tail)
        if len(single) <= LINE_LENGTH:
            lines.append(single)
        elif len(pad) + 4 + len(body) <= LINE_LENGTH:
            lines += [pad + item.head, f"{pad}    {body}", pad + item.tail]
        else:
            comma = "," if item.comma else ""
            lines += [pad + item.head, *(f"{pad}    {part}{comma}" for part in item.parts)]
            lines.append(pad + item.tail)
    return lines


def literal(value: Any) -> str:
    """Python literal of a JSON scalar, with double-quoted strings."""
    return json.dumps(value) if isinstance(value, str) else repr(value)


def collection(head: str, values: list[Any], brackets: str) -> str | Wrap:
    """Assignment or loop header over a tuple or set of literals."""
    parts = tuple(literal(value) for value in values)
    if len(parts) == 1 and brackets[0] == "(":
        return f"{head}({parts[0]},){brackets[2:]}"
    return Wrap(head + brackets[0], parts, brackets[1:])


def _text(text: str) -> str:
    """String literal of a message, an f-string if it names variables."""
    return f'f"{text}"' if "{" in text else f'"{text}"'


def _raise(error: str, message: str) -> Wrap:
    return Wrap(f"raise {error}(", (_text(message),), ")", comma=False)


def _isinstance(var: str, names: list[str]) -> str:
    return f"isinstance({var}, {names[0] if len(names) == 1 else '(' + ', '.join(names) + ')'})"


def _suffix(depth: int) -> str:
    return "" if depth == 1 else str(depth)


Scope = dict[str, str]


def _item(ref: TypeRef, depth: int, scope: Scope | None) -> str:
    """Name of the loop variable for the items of ``ref``.

    Loops of one function share ``scope``: a name is not used for values of two types.
    """
    name = base = f"item{_suffix(depth)}"
    hint = ref.item.hint if ref.item else "Any"
    counter = 2
    while scope is not None and scope.setdefault(name, hint) != hint:
        name = f"{base}_{counter}"
        counter += 1
    return name


def assign(target: str, expression: str) -> str | Wrap:
    """``target = expression``, which can be split if it is a comprehension or a choice."""
    brackets = expression[:1] + expression[-1:]
    if brackets in ("[]", "{}") and " for " in expression:
        item, loop = expression[1:-1].rsplit(" for ", 1)
        head = f"{target} = {brackets[0]}"
        return Wrap(head, (item, f"for {loop}"), brackets[1], sep=" ", comma=False)
    if " if isinstance(" in expression and " else " in expression:
        value, rest = expression.split(" if ", 1)
        condition, other = rest.rsplit(" else ", 1)
        parts = (value, f"if {condition}", f"else {other}")
        single = f"{target} = {expression}"
        return Wrap(f"{target} = (", parts, ")", sep=" ", comma=False, single=single)
    single = f"{target} = {expression}"
    if "(" not in expression or (expression.endswith("()") and expression.count("(") == 1):
        return Wrap(f"{target} = (", (expression,), ")", comma=False, single=single)
    return single


def invalid(ref: TypeRef, var: str) -> str | None:
    """Condition that is true when ``var`` does not have the type ``ref``.

    Enums, dates and UUIDs have none: converting the value checks it.
    """
    if ref.kind in ("any", "enum", "format"):
        return None
    if ref.kind == "int":
        return f"not isinstance({var}, int) or isinstance({var}, bool)"
    if ref.kind == "float":
        return f"not isinstance({var}, (int, float)) or isinstance({var}, bool)"
    if ref.kind != "union":
        return f"not isinstance({var}, {ref.label})"
    kinds = {option.kind for option in ref.options}
    names = [option.label for option in ref.options if option.kind != "float"]
    if "float" in kinds and "int" not in kinds:
        names += ["int", "float"]
    elif "float" in kinds:
        names.append("float")
    if kinds & {"int", "float"} and "bool" not in kinds:  # True and False are not numbers
        return f"not {_isinstance(var, names)} or isinstance({var}, bool)"
    return f"not {_isinstance(var, names)}"


def check(ref: TypeRef, var: str, path: str, depth: int = 1, scope: Scope | None = None) -> Code:
    """Statements raising TypeError unless ``var``, and what it contains, has type ``ref``."""
    block: Code = []
    if condition := invalid(ref, var):
        block += code(f"if {condition}:")
        block += indent(code(_raise("TypeError", f"{path} must be {ref.label}")))
    if ref.kind in ("list", "dict") and ref.item:
        n, item = _suffix(depth), _item(ref, depth, scope)
        if ref.kind == "list":
            loop, place = f"for index{n}, {item} in enumerate({var}):", f"[{{index{n}}}]"
        else:
            loop, place = f"for key{n}, {item} in {var}.items():", f"[{{key{n}!r}}]"
        if inner := check(ref.item, item, path + place, depth + 1, scope):
            block += code(loop) + indent(inner)
    return block


def coerce(ref: TypeRef, var: str, depth: int = 1) -> str:
    """Expression turning the raw form of enums, dates and UUIDs in ``var`` into objects."""
    if ref.kind == "enum":
        return f"{ref.name}({var})"
    if ref.kind == "format":
        return f"_parse({ref.name}, {var})"
    return _comprehension(ref, var, depth, coerce) if ref.coerced else var


def dump(ref: TypeRef, var: str, depth: int = 1) -> str:
    """Expression turning ``var`` into JSON-serializable values."""
    if ref.kind == "class":
        return f"{var}.as_dict()"
    if ref.kind == "enum":
        return f"{var}.value"
    if ref.kind == "format":
        return f"str({var})" if str(ref.name).endswith("UUID") else f"{var}.isoformat()"
    if ref.kind == "union" and ref.classes:
        return f"{var}.as_dict() if {_isinstance(var, ref.classes)} else {var}"
    if ref.item and (ref.item.coerced or ref.item.classes):
        return _comprehension(ref, var, depth, dump)
    return var


def _comprehension(ref: TypeRef, var: str, depth: int, convert: Any) -> str:
    n = _suffix(depth)
    assert ref.item
    inner = convert(ref.item, f"item{n}", depth + 1)
    if ref.kind == "list":
        return f"[{inner} for item{n} in {var}]"
    return f"{{key{n}: {inner} for key{n}, item{n} in {var}.items()}}"


def _load_call(ref: TypeRef, var: str, path: str) -> tuple[str, ...] | None:
    """Arguments of the ``_at`` call building the object(s) of ``ref`` from a dict."""
    names = ref.classes
    if ref.kind == "class":
        return (_text(path), f"{ref.name}.from_dict", var)
    if ref.kind == "union" and names and all(option.kind != "dict" for option in ref.options):
        if len(names) == 1:
            return (_text(path), f"{names[0]}.from_dict", var)
        return (_text(path), "_first", var, *names)
    return None


def _load_parts(ref: TypeRef, var: str, path: str, depth: int) -> tuple[str, str, str] | None:
    """Brackets and body of the comprehension loading the classes inside a list or dict."""
    if ref.kind not in ("list", "dict") or not ref.item or not ref.item.classes:
        return None
    n = _suffix(depth)
    if ref.kind == "list":
        inner = load(ref.item, f"item{n}", f"{path}[{{index{n}}}]", depth + 1)
        return "[]", inner, f"for index{n}, item{n} in enumerate({var})"
    inner = load(ref.item, f"item{n}", f"{path}[{{key{n}!r}}]", depth + 1)
    return "{}", f"key{n}: {inner}", f"for key{n}, item{n} in {var}.items()"


def load(ref: TypeRef, var: str, path: str, depth: int = 1) -> str:
    """Expression building the generated classes inside the JSON value ``var``.

    Values of the wrong shape are left as they are: the type check reports them.
    """
    if call := _load_call(ref, var, path):
        built = f"_at({', '.join(call)})"
        return built if ref.kind == "class" else f"{built} if isinstance({var}, dict) else {var}"
    if parts := _load_parts(ref, var, path, depth):
        brackets, inner, loop = parts
        return (
            f"{brackets[0]}{inner} {loop}{brackets[1]} if isinstance({var}, {ref.kind}) else {var}"
        )
    return var


def load_block(ref: TypeRef, target: str, path: str) -> Code:
    """Statements assigning to ``target`` the local ``value``, loaded as ``ref``."""
    if ref.kind == "class" and (call := _load_call(ref, "value", path)):
        return code(Wrap(f"{target} = _at(", call, ")"))
    if parts := _load_parts(ref, "value", path, 1):
        brackets, inner, loop = parts
        convert = Wrap(f"value = {brackets[0]}", (inner, loop), brackets[1], sep=" ", comma=False)
        block = code(f"if isinstance(value, {ref.kind}):") + indent(code(convert))
        return block + code(f"{target} = value")
    return code(assign(target, load(ref, "value", path)))


def walk(ref: TypeRef, var: str, path: str, depth: int = 1, scope: Scope | None = None) -> Code:
    """Statements validating the objects of generated classes inside ``var``."""
    if ref.kind == "class":
        return code(f"_at({_text(path)}, {var}.validate)")
    if ref.kind == "union" and ref.classes:
        block = code(f"if {_isinstance(var, ref.classes)}:")
        return block + indent(code(f"_at({_text(path)}, {var}.validate)"))
    if ref.kind in ("list", "dict") and ref.item and ref.item.classes:
        n, item = _suffix(depth), _item(ref, depth, scope)
        if ref.kind == "list":
            loop, place = f"for index{n}, {item} in enumerate({var}):", f"[{{index{n}}}]"
        else:
            loop, place = f"for key{n}, {item} in {var}.items():", f"[{{key{n}!r}}]"
        return code(loop) + indent(walk(ref.item, item, path + place, depth + 1, scope))
    return []


def guarded(var: str, block: Code) -> Code:
    """``block``, run only if ``var`` is set."""
    if not block:
        return []
    first = block[0][1]
    if len(block) == 2 and isinstance(first, str) and first.startswith("if "):
        condition = first[3:-1]
        if " or " in condition:
            condition = f"({condition})"
        line = f"if {var} is not None and {condition}:"
        if len(line) + 8 <= LINE_LENGTH:
            return [(0, line), block[1]]
    return code(f"if {var} is not None:") + indent(block)


def values_check(var: str, name: str, constant: str) -> Code:
    """Statements raising ValueError unless ``var`` is one of the values of an inline enum."""
    message = f"{name} must be one of {{self.{constant}}}"
    return code(f"if {var} not in self.{constant}:") + indent(code(_raise("ValueError", message)))


def required_check(owner: str, names: list[str]) -> Code:
    if not names:
        return []
    block = code(
        collection("for name in ", names, "():"), f"    if getattr({owner}, name) is None:"
    )
    return block + indent(indent(code(_raise("ValueError", "{name} is required"))))


def unknown_check(class_name: str) -> Code:
    message = f"{{key}} is not a property of {class_name}"
    block = code("for key in data:", "    if key not in known:")
    return block + indent(indent(code(_raise("ValueError", message))))


# Helper functions of the generated module, written only if the classes use them.
HELPERS = {
    "_at": '''\
def _at(path: str, function: Any, *args: Any) -> Any:
    """Call function, adding to its errors where the value is in the document."""
    try:
        return function(*args)
    except (TypeError, ValueError) as error:
        kind = TypeError if isinstance(error, TypeError) else ValueError
        raise kind(f"{path}: {error}") from None''',
    "_first": '''\
def _first(data: Any, *classes: Any) -> Any:
    """Build an object of the first of the classes that accepts data."""
    errors = []
    for cls in classes:
        try:
            return cls.from_dict(data)
        except (TypeError, ValueError) as error:
            errors.append(f"not {cls.__name__} ({error})")
    raise ValueError(", ".join(errors))''',
    "_parse": '''\
def _parse(cls: Any, value: Any) -> Any:
    """Return value as a date, time or UUID, parsing it if it is text."""
    if type(value) is cls:
        return value
    if not isinstance(value, str):
        raise TypeError(f"expected {cls.__name__} or str, not {type(value).__name__}")
    if hasattr(cls, "fromisoformat"):
        # Python 3.10 does not read the "Z" suffix of UTC times.
        return cls.fromisoformat(value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value)
    return cls(value)''',
}
