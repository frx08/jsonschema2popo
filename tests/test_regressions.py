"""One test per bug reported in the issues, pull requests and forks of the 0.x versions."""

from __future__ import annotations

import json
import subprocess
import sys

from jsonschema2popo import generate

# Excerpt of the schema attached to issue #12.
LABWARE = {
    "$id": "opentronsLabwareSchemaV2",
    "$schema": "http://json-schema.org/draft-07/schema#",
    "definitions": {
        "positiveNumber": {"type": "number", "minimum": 0},
        "brandData": {
            "type": "object",
            "additionalProperties": False,
            "required": ["brand"],
            "properties": {
                "brand": {"type": "string", "description": "Brand/manufacturer name"},
                "brandId": {"type": "array", "items": {"type": "string"}},
            },
        },
        "displayCategory": {
            "type": "string",
            "enum": ["tipRack", "tubeRack", "reservoir", "trash", "wellPlate", "other"],
        },
        "safeString": {"type": "string", "pattern": "^[a-z0-9._]+$"},
    },
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "brand": {"$ref": "#/definitions/brandData"},
        "metadata": {
            "type": "object",
            "properties": {
                "displayName": {"type": "string"},
                "displayCategory": {"$ref": "#/definitions/displayCategory"},
                "displayVolumeUnits": {"type": "string", "enum": ["µL", "mL", "L"]},
            },
        },
        "namespace": {"$ref": "#/definitions/safeString"},
        "depth": {"$ref": "#/definitions/positiveNumber"},
    },
}


def test_issue_12_enumerations_are_generated(build):
    m = build(LABWARE)
    assert [member.value for member in m.DisplayCategory] == LABWARE["definitions"][
        "displayCategory"
    ]["enum"]
    assert m.DisplayCategory.TIP_RACK.value == "tipRack"
    # Definitions that only constrain a primitive type do not become empty classes.
    assert not hasattr(m, "PositiveNumber") and not hasattr(m, "SafeString")
    data = {
        "brand": {"brand": "acme", "brandId": ["1"]},
        "metadata": {"displayCategory": "trash", "displayVolumeUnits": "µL"},
        "namespace": "a.b",
        "depth": 2,
    }
    labware = m.RootObject.from_dict(data)
    assert labware.metadata.displayCategory is m.DisplayCategory.TRASH
    assert labware.as_dict() == data


def test_issue_7_enum_values_reserved_by_enum_and_json_encoding(build):
    schema = {
        "definitions": {"kind": {"enum": ["_whatever_", "__dunder__", "mro", "name"]}},
        "type": "object",
        "properties": {
            "kind": {"$ref": "#/definitions/kind"},
            "inline": {"type": "string", "enum": ["_whatever_", "other"]},
        },
    }
    m = build(schema)
    obj = m.RootObject(kind="_whatever_", inline="_whatever_")
    assert obj.kind is m.Kind.WHATEVER and obj.inline == "_whatever_"
    assert json.dumps(obj.as_dict()) == '{"kind": "_whatever_", "inline": "_whatever_"}'


def test_issue_8_schema_with_only_definitions(build):
    schema = {
        "definitions": {
            "address": {
                "type": "object",
                "properties": {
                    "street_address": {"type": "string"},
                    "city": {"type": "string"},
                    "state": {"type": "string"},
                },
                "required": ["street_address", "city", "state"],
            }
        }
    }
    m = build(schema)
    assert m.Address(city="x").as_dict() == {"city": "x"}
    assert not hasattr(m, "RootObject")


def test_issue_11_no_networkx():
    code = "import sys, jsonschema2popo; sys.exit('networkx' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


def test_pr_2_enum_setter_stores_the_value(build):
    schema = {"type": "object", "properties": {"color": {"type": "string", "enum": ["a", "b"]}}}
    obj = build(schema).RootObject()
    obj.color = "b"
    assert obj.color == "b"


def test_pr_3_constructor_arguments_follow_the_schema_order(build):
    names = ["zeta", "alpha", "mid", "beta"]
    schema = {"type": "object", "properties": {name: {"type": "integer"} for name in names}}
    obj = build(schema).RootObject(1, 2, 3, 4)
    assert list(obj.as_dict().items()) == list(zip(names, [1, 2, 3, 4], strict=True))


def test_pr_4_class_order_is_stable_and_follows_dependencies():
    def leaf(ref=None):
        prop = {"$ref": f"#/definitions/{ref}"} if ref else {"type": "string"}
        return {"type": "object", "properties": {"p": prop}}

    schema = {
        "definitions": {"d": leaf("b"), "a": leaf(), "c": leaf("d"), "b": leaf(), "e": leaf()},
        "type": "object",
        "properties": {"c": {"$ref": "#/definitions/c"}},
    }
    code = generate(schema)
    classes = [line.split()[1].rstrip(":") for line in code.splitlines() if line[:6] == "class "]
    assert classes == ["B", "D", "A", "C", "E", "RootObject"]
    assert all(generate(schema) == code for _ in range(5))


def test_pr_6_objects_without_properties_do_not_break_the_module(build):
    schema = {
        "definitions": {
            "empty": {"type": "object"},
            "alsoEmpty": {"type": "object", "properties": {}},
            "full": {"type": "object", "properties": {"x": {"type": "string"}}},
        },
        "type": "object",
        "properties": {
            "empty": {"$ref": "#/definitions/empty"},
            "alsoEmpty": {"$ref": "#/definitions/alsoEmpty"},
        },
    }
    m = build(schema)  # the module compiles
    obj = m.RootObject(empty={"free": "form"}, alsoEmpty={})
    assert obj.as_dict() == {"empty": {"free": "form"}, "alsoEmpty": {}}


def test_fork_schema_without_definitions_and_array_items_without_format(build):
    schema = {
        "type": "object",
        "properties": {"tags": {"type": "array", "items": [{"type": "string"}]}},
    }
    assert build(schema).RootObject(tags=["a"]).as_dict() == {"tags": ["a"]}
