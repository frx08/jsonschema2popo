"""Property-based tests: random schemas must give modules that work."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from types import ModuleType
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from jsonschema2popo import SchemaError, generate

# Names that are keywords, builtins, or that the generated code uses itself.
NAMES = [
    "D0", "D1", "FuzzRoot",
    "a", "b", "name", "camelCase", "snake_case", "UPPER", "my-prop", "x y", "1st", "", "ünï",
    "class", "def", "None", "type", "list", "dict", "str", "int", "bool", "float", "id",
    "property", "classmethod", "self", "cls", "value", "data", "obj", "key", "item", "items",
    "index", "known", "name_", "error", "path", "function", "args", "kind", "errors",
    "uuid", "datetime", "enum", "dataclasses", "Any", "field", "additional_properties",
    "as_dict", "from_dict", "validate", "_at", "_parse", "_first", "__init__", "__class__",
    "isinstance", "getattr", "setattr", "vars", "enumerate", "TypeError", "ValueError",
]  # fmt: skip
EXTRA_NAMES = ["zz-extra", "zzExtra2", "zz extra 3"]
ENUM_VALUES = ["a", "B c", "_x_", "__y__", "1st", "", "class", "ünï", "mro", "name", "value"]
FORMAT_SAMPLES = {
    "date-time": ["2024-05-06T07:08:09+00:00", "2024-05-06T07:08:09.123456"],
    "date": ["2024-05-06"],
    "time": ["07:08:09", "07:08:09.500000"],
    "uuid": ["12345678-1234-5678-1234-567812345678"],
}
SCALARS = st.one_of(
    st.text(max_size=5), st.integers(-9, 9), st.booleans(), st.floats(-9, 9, allow_nan=False)
)
OPTIONS = st.fixed_dictionaries(
    {
        "style": st.sampled_from(["classes", "dataclasses"]),
        "snake_case": st.booleans(),
        "formats": st.booleans(),
    }
)
# Set HYPOTHESIS_MAX_EXAMPLES=2000 to look for new bugs rather than regressions.
SETTINGS = settings(
    max_examples=int(os.environ.get("HYPOTHESIS_MAX_EXAMPLES", "100")),
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)


def schemas(definitions: int) -> st.SearchStrategy[dict[str, Any]]:
    """Schemas in the supported subset, referring to the first ``definitions`` definitions."""
    leaves = [
        st.sampled_from(
            [
                {"type": "string"},
                {"type": "integer"},
                {"type": "number"},
                {"type": "boolean"},
                {"type": ["string", "null"]},
                {"type": ["string", "integer"]},
                {"type": ["number", "boolean"]},
                {"type": "object"},
                {"type": "array"},
                {},
            ]
        ),
        st.sampled_from(sorted(FORMAT_SAMPLES)).map(lambda f: {"type": "string", "format": f}),
        st.lists(st.sampled_from(ENUM_VALUES), min_size=1, max_size=4, unique=True).map(
            lambda values: {"type": "string", "enum": values}
        ),
    ]
    if definitions:
        leaves.append(
            st.integers(0, definitions - 1).map(lambda n: {"$ref": f"#/definitions/d{n}"})
        )

    def extend(children: st.SearchStrategy[Any]) -> st.SearchStrategy[Any]:
        return st.one_of(
            children.map(lambda items: {"type": "array", "items": items}),
            children.map(lambda values: {"type": "object", "additionalProperties": values}),
            objects(children),
            st.lists(children, min_size=2, max_size=3).map(lambda options: {"oneOf": options}),
            children.map(lambda option: {"anyOf": [option, {"type": "null"}]}),
        )

    return st.recursive(st.one_of(leaves), extend, max_leaves=8)


@st.composite
def objects(draw: st.DrawFn, children: st.SearchStrategy[Any]) -> dict[str, Any]:
    properties = draw(st.dictionaries(st.sampled_from(NAMES), children, min_size=1, max_size=5))
    schema: dict[str, Any] = {"type": "object", "properties": properties}
    schema["required"] = draw(st.lists(st.sampled_from(sorted(properties)), unique=True))
    additional = draw(st.one_of(st.none(), st.booleans(), children))
    if additional is not None:
        schema["additionalProperties"] = additional
    return schema


@st.composite
def documents(draw: st.DrawFn) -> dict[str, Any]:
    """A schema whose definitions refer only to earlier ones, so that instances are finite."""
    definitions: dict[str, Any] = {}
    for n in range(draw(st.integers(0, 4))):
        definitions[f"d{n}"] = draw(
            st.one_of(
                objects(schemas(n)),
                schemas(n),
                st.lists(st.sampled_from(ENUM_VALUES), min_size=1, unique=True).map(
                    lambda values: {"enum": values}
                ),
                st.lists(st.integers(-3, 3), min_size=1, unique=True).map(
                    lambda values: {"enum": values}
                ),
            )
        )
    document = draw(objects(schemas(len(definitions))))
    if definitions:
        document["definitions"] = definitions
    if draw(st.booleans()):
        document["title"] = draw(st.sampled_from(["order", "my title", "None", "d0", "Any"]))
    return document


def instances(schema: dict[str, Any], document: dict[str, Any]) -> st.SearchStrategy[Any]:
    """JSON values that are valid for ``schema``."""
    if "$ref" in schema:
        return instances(document["definitions"][schema["$ref"].rsplit("/", 1)[-1]], document)
    for combinator in ("oneOf", "anyOf"):
        if combinator in schema:
            options = [option for option in schema[combinator] if option != {"type": "null"}]
            return st.one_of([instances(option, document) for option in options])
    if "enum" in schema:
        return st.sampled_from(schema["enum"])
    kind = schema.get("type")
    if isinstance(kind, list):
        return st.one_of([instances({"type": k}, document) for k in kind if k != "null"])
    if kind == "string":
        samples = FORMAT_SAMPLES.get(schema.get("format", ""))
        return st.sampled_from(samples) if samples else st.text(max_size=5)
    if kind == "integer":
        return st.integers(-99, 99)
    if kind == "number":
        return st.one_of(st.integers(-99, 99), st.floats(-99, 99, allow_nan=False))
    if kind == "boolean":
        return st.booleans()
    if kind == "array":
        return st.lists(instances(schema.get("items", {}), document), max_size=3)
    if kind == "object":
        return object_instances(schema, document)
    return st.one_of(SCALARS, st.lists(SCALARS, max_size=2), st.dictionaries(SCALARS.filter(
        lambda key: isinstance(key, str)), SCALARS, max_size=2))  # fmt: skip


@st.composite
def object_instances(draw: st.DrawFn, schema: dict[str, Any], document: dict[str, Any]) -> Any:
    data = {}
    properties = schema.get("properties", {})
    for key, subschema in properties.items():
        if key in schema.get("required", []) or draw(st.booleans()):
            data[key] = draw(instances(subschema, document))
    additional = schema.get("additionalProperties", True)
    if additional is not False:
        extra = {} if additional is True else additional
        names = st.sampled_from(EXTRA_NAMES) if properties else st.text(max_size=3)
        data.update(draw(st.dictionaries(names, instances(extra, document), max_size=2)))
    return data


def load(code: str) -> ModuleType:
    module = ModuleType("fuzzed")
    sys.modules["fuzzed"] = module
    exec(compile(code, "<fuzzed>", "exec"), module.__dict__)
    return module


def classes(module: ModuleType) -> list[type]:
    return [value for value in vars(module).values() if hasattr(value, "from_dict")]


@SETTINGS
@given(document=documents(), options=OPTIONS, data=st.data())
def test_valid_documents_round_trip(document, options, data):
    module = load(generate(document, root_name="FuzzRoot", **options))
    root = module.FuzzRoot
    value = data.draw(instances({k: v for k, v in document.items() if k != "$ref"}, document))
    obj = root.from_dict(copy.deepcopy(value))
    assert obj.as_dict() == value
    assert json.loads(json.dumps(obj.as_dict())) == value
    assert root.from_dict(obj.as_dict()) == obj
    obj.validate()
    repr(obj)


@SETTINGS
@given(document=documents(), options=OPTIONS)
def test_every_class_can_be_created_empty(document, options):
    module = load(generate(document, **options))
    for cls in classes(module):
        obj = cls()
        json.dumps(obj.as_dict())
        assert obj == cls()
        for check in (obj.validate, lambda cls=cls, obj=obj: cls.from_dict(obj.as_dict())):
            try:
                check()
            except ValueError as error:
                assert "is required" in str(error)


KEYWORDS = [
    "type", "properties", "items", "enum", "$ref", "allOf", "anyOf", "oneOf", "required",
    "additionalProperties", "definitions", "$defs", "default", "format", "description", "title",
    "patternProperties", "prefixItems", "const",
]  # fmt: skip
JUNK = st.recursive(
    st.one_of(
        st.none(),
        st.booleans(),
        st.integers(-2, 2),
        st.sampled_from(
            ["string", "integer", "object", "array", "null", "date", "uuid", "#", "#/a", "a",
             "#/definitions/a", "#/properties/a", "x.json", '"""', "\\", "a\nb"]
        ),
    ),
    lambda children: st.one_of(
        st.lists(children, max_size=3),
        st.dictionaries(st.sampled_from([*KEYWORDS, "a", "b"]), children, max_size=5),
    ),
    max_leaves=20,
)  # fmt: skip


@SETTINGS
@given(document=st.dictionaries(st.sampled_from(KEYWORDS), JUNK, max_size=6), options=OPTIONS)
@pytest.mark.filterwarnings("ignore:unsupported")
def test_any_document_gives_an_error_or_a_module_that_loads(document, options):
    try:
        code = generate(document, **options)
    except SchemaError:
        return
    for cls in classes(load(code)):
        cls().as_dict()


@pytest.fixture(scope="module")
def modules(tmp_path_factory):
    return tmp_path_factory.mktemp("fuzzed")


@settings(max_examples=40, deadline=None, suppress_health_check=list(HealthCheck))
@given(document=documents(), options=OPTIONS)
def test_write_random_modules(modules, document, options):
    path = modules / f"m{len(list(modules.iterdir())):03d}.py"
    path.write_text(generate(document, **options))


def test_random_modules_pass_mypy_strict(modules):
    """Must run after the test that writes the modules."""
    pytest.importorskip("mypy")
    result = subprocess.run(
        [sys.executable, "-m", "mypy", "--strict", "--no-error-summary", str(modules)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout[-3000:]
