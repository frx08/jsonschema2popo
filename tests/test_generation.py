"""Behaviour of the generated classes."""

from __future__ import annotations

import enum
import inspect
import json

import pytest

from jsonschema2popo import SchemaError, generate

PERSON = {
    "title": "Person",
    "definitions": {
        "address": {
            "type": "object",
            "properties": {"street": {"type": "string"}, "city": {"type": "string"}},
        }
    },
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "Full name."},
        "age": {"type": "integer"},
        "height": {"type": "number"},
        "active": {"type": "boolean", "default": True},
        "address": {"$ref": "#/definitions/address"},
        "previous": {"type": "array", "items": {"$ref": "#/definitions/address"}},
        "nicknames": {"type": "array", "items": {"type": "string"}},
        "extra": {"type": "object"},
        "anything": {},
    },
}


def test_properties_are_typed(build):
    m = build(PERSON)
    person = m.Person(name="Ada", age=36)
    assert (person.name, person.age, person.height) == ("Ada", 36, None)
    person.height = 170  # an integer is a valid JSON number
    person.height = 1.7
    person.anything = object()
    for attribute, value in [
        ("name", 1),
        ("age", "36"),
        ("age", 1.5),
        ("age", True),  # bool is a subclass of int, but not a JSON integer
        ("height", False),
        ("active", 1),
        ("address", {"street": "x"}),
        ("previous", m.Address()),
        ("previous", [{"street": "x"}]),
        ("nicknames", ["a", 1]),
        ("extra", []),
    ]:
        with pytest.raises(TypeError, match=attribute):
            setattr(person, attribute, value)
    with pytest.raises(TypeError):
        m.Person(name=1)  # the constructor validates too


def test_none_unsets_a_property(build):
    person = build(PERSON).Person(name="Ada")
    person.name = None
    assert person.as_dict() == {"active": True}


def test_defaults(build):
    schema = {
        "type": "object",
        "properties": {
            "s": {"type": "string", "default": 'it\'s "quoted"\n'},
            "i": {"type": "integer", "default": 3},
            "f": {"type": "number", "default": 1},
            "b": {"type": "boolean", "default": False},
            "wrong": {"type": "integer", "default": "three"},
            "mutable": {"type": "array", "default": []},
        },
    }
    obj = build(schema).RootObject()
    assert (obj.s, obj.i, obj.f, obj.b) == ('it\'s "quoted"\n', 3, 1, False)
    assert obj.wrong is None and obj.mutable is None


def test_round_trip_through_json(build):
    m = build(PERSON)
    data = {
        "name": "Ada",
        "age": 36,
        "active": False,
        "address": {"street": "1 Main St", "city": "London"},
        "previous": [{"city": "Paris"}, {}],
        "nicknames": ["a"],
        "extra": {"k": [1, 2]},
        "anything": 1.5,
    }
    person = m.Person.from_dict(json.loads(json.dumps(data)))
    assert isinstance(person.address, m.Address)
    assert person.previous[0].city == "Paris"
    assert json.loads(json.dumps(person.as_dict())) == data
    assert person == m.Person.from_dict(data)
    assert person != m.Person.from_dict({**data, "age": 37})
    assert person != data


def test_from_dict_keeps_defaults_and_treats_null_as_unset(build):
    person = build(PERSON).Person.from_dict({"name": None})
    assert person.as_dict() == {"active": True}


def test_repr(build):
    m = build(PERSON)
    address = m.Address(street="x")
    assert repr(address) == "Address(street='x', city=None, additional_properties={})"


def test_descriptions_become_docstrings(build):
    schema = {
        "description": 'Ends with a "quote"',
        "type": "object",
        "properties": {
            "a": {"type": "string", "description": 'Triple """ and \\ backslash\n\n  two lines '},
        },
    }
    m = build(schema)
    assert m.RootObject.__doc__ == 'Ends with a "quote" '
    assert inspect.getdoc(m.RootObject.a) == 'Triple """ and \\ backslash\n\ntwo lines'


def test_named_enum_becomes_an_enum_class(build):
    schema = {
        "definitions": {
            "color": {"type": "string", "enum": ["red", "darkGreen", "dark-green", "1x", "", None]},
            "level": {"enum": [1, -1, 2.5]},
        },
        "type": "object",
        "properties": {
            "color": {"$ref": "#/definitions/color", "default": "red"},
            "level": {"$ref": "#/definitions/level"},
            "palette": {"type": "array", "items": {"$ref": "#/definitions/color"}},
            "grid": {"type": "array", "items": {"type": "array", "items": {"$ref": "#/$defs/c"}}},
        },
        "$defs": {"c": {"$ref": "#/definitions/color"}},
    }
    m = build(schema)
    assert issubclass(m.Color, enum.Enum)
    assert [c.name for c in m.Color] == ["RED", "DARK_GREEN", "DARK_GREEN_2", "VALUE_1_X", "EMPTY"]
    assert [c.name for c in m.Level] == ["VALUE_1", "VALUE_MINUS_1", "VALUE_2_5"]

    obj = m.RootObject()
    assert obj.color is m.Color.RED  # the default is converted too
    obj.color = "darkGreen"
    assert obj.color is m.Color.DARK_GREEN
    obj.color = m.Color.RED
    obj.level = -1
    obj.palette = ["red", m.Color.DARK_GREEN]
    obj.grid = [["red"], []]
    assert obj.palette == [m.Color.RED, m.Color.DARK_GREEN]
    with pytest.raises(ValueError, match="blue"):
        obj.color = "blue"
    with pytest.raises(ValueError):
        obj.palette = ["blue"]

    data = {"color": "red", "level": -1, "palette": ["red", "darkGreen"], "grid": [["red"], []]}
    assert json.loads(json.dumps(obj.as_dict())) == data
    assert m.RootObject.from_dict(data) == obj


def test_inline_enum_restricts_the_values(build):
    schema = {
        "type": "object",
        "properties": {
            "size": {"type": "string", "enum": ["S", "M"], "default": "M"},
            "sizeValues": {"enum": [1, "one"], "default": 2},
            "one": {"enum": ["only"]},
        },
    }
    m = build(schema, snake_case=True)
    assert m.RootObject.SIZE_VALUES == ("S", "M")
    assert m.RootObject.SIZE_VALUES_VALUES == (1, "one")
    assert m.RootObject.ONE_VALUES == ("only",)
    obj = m.RootObject()
    assert obj.size == "M" and obj.size_values is None  # 2 is not an allowed default
    obj.size = "S"
    obj.size_values = "one"
    with pytest.raises(ValueError, match="size must be one of"):
        obj.size = "XL"
    with pytest.raises(TypeError):
        obj.size = 1
    assert obj.as_dict() == {"size": "S", "sizeValues": "one"}


def test_inline_objects_become_classes(build):
    schema = {
        "title": "order",
        "type": "object",
        "properties": {
            "customer": {"type": "object", "properties": {"name": {"type": "string"}}},
            "lines": {
                "type": "array",
                "items": {"properties": {"sku": {"type": "string"}}},
            },
            "tuple": {"type": "array", "items": [{"type": "string"}, {"type": "integer"}]},
            "single": {"type": "array", "items": [{"type": "integer"}]},
        },
    }
    m = build(schema)
    data = {"customer": {"name": "Ada"}, "lines": [{"sku": "a"}], "tuple": ["a", 1], "single": [1]}
    order = m.Order.from_dict(data)
    assert isinstance(order.customer, m.OrderCustomer)
    assert isinstance(order.lines[0], m.OrderLinesItem)
    assert order.as_dict() == data
    with pytest.raises(TypeError):
        order.single = ["a"]


def test_recursive_schema(build):
    schema = {
        "definitions": {
            "node": {
                "type": "object",
                "properties": {
                    "value": {"type": "integer"},
                    "children": {"type": "array", "items": {"$ref": "#/definitions/node"}},
                    "root": {"$ref": "#"},
                },
            }
        },
        "type": "object",
        "properties": {"tree": {"$ref": "#/definitions/node"}},
    }
    m = build(schema)
    data = {"tree": {"value": 1, "children": [{"value": 2, "children": []}], "root": {}}}
    assert m.RootObject.from_dict(data).as_dict() == data


def test_nullable_and_combined_types(build):
    address = {"type": "object", "properties": {"city": {"type": "string"}}}
    schema = {
        "definitions": {
            "address": address,
            "named": {"type": "object", "properties": {"name": {"type": "string"}}},
            "aliasA": {"$ref": "#/definitions/aliasB"},
            "aliasB": {"$ref": "#/definitions/aliasA"},
            "positive": {"type": "number", "minimum": 0},
            "place": {
                "allOf": [{"$ref": "#/definitions/address"}, {"$ref": "#/definitions/named"}],
                "properties": {"rating": {"$ref": "#/definitions/positive"}},
            },
        },
        "type": "object",
        "properties": {
            "a": {"type": ["string", "null"]},
            "b": {"oneOf": [{"$ref": "#/definitions/address"}, {"type": "null"}]},
            "c": {"allOf": [{"$ref": "#/definitions/address"}]},
            "d": {"anyOf": [{"type": "string"}, {"type": "integer"}]},
            "e": {"type": ["string", "integer"]},
            "f": {"$ref": "#/definitions/aliasA"},
            "g": {"type": "null"},
            "place": {"$ref": "#/definitions/place"},
            "pointer": {"$ref": "#/definitions/address/properties/city"},
        },
    }
    m = build(schema)
    obj = m.RootObject(a="x", b=m.Address(), c=m.Address(), d=1, e="s", f=[], pointer="p")
    obj.d = "either"
    with pytest.raises(TypeError):
        obj.b = "x"
    with pytest.raises(TypeError):
        obj.pointer = 1
    place = m.Place(city="Rome", name="Forum", rating=5)
    assert place.as_dict() == {"city": "Rome", "name": "Forum", "rating": 5}
    assert not hasattr(m, "Positive")  # a plain alias needs no class


def test_awkward_names(build):
    schema = {
        "title": "my schema-title",
        "definitions": {
            "None": {"type": "object", "properties": {"x": {"type": "string"}}},
            "2d point": {"type": "object", "properties": {"x": {"type": "number"}}},
            "a/b~c": {"type": "object", "properties": {"x": {"type": "number"}}},
            "Any": {"type": "object", "properties": {"x": {"type": "number"}}},
            "MySchemaTitle": {"type": "object", "properties": {"x": {"type": "number"}}},
        },
        "type": "object",
        "properties": {
            "class": {"type": "string"},
            "my-prop": {"type": "string"},
            "my_prop": {"type": "string"},
            "1st": {"type": "string"},
            "$id": {"type": "string"},
            "_private_": {"type": "string"},
            "as_dict": {"type": "string"},
            "self": {"type": "string"},
            "café": {"type": "string"},
            "": {"type": "string"},
            "list": {"type": "array", "items": {"type": "string"}},
            "str": {"type": "string"},
            "property": {"type": "string"},
            "classmethod": {"type": "string"},
            "none": {"$ref": "#/definitions/None"},
            "ABC": {"$ref": "#/definitions/a~1b~0c"},
            "MySchemaTitle": {"type": "string"},
            "slash": {"$ref": "#/definitions/a~1b~0c"},
        },
    }
    m = build(schema)
    for name in ("None_", "Model2dPoint", "ABC", "Any_2", "MySchemaTitle", "MySchemaTitle_2"):
        assert isinstance(getattr(m, name), type), name
    data = dict.fromkeys(schema["properties"], "v")
    data.update(list=["v"], none={"x": "v"}, slash={"x": 1}, ABC={"x": 2})
    obj = m.MySchemaTitle_2.from_dict(data)
    assert obj.as_dict() == data
    assert obj.class_ == obj.my_prop == obj.my_prop_2 == obj.field_1st == obj.id == "v"
    assert obj.private == obj.as_dict_2 == obj.self_2 == obj.cafe == obj.field == obj.str_ == "v"
    assert obj.property_ == obj.classmethod_ == "v" and obj.list_ == ["v"]
    assert obj.ABC_.x == 2 and obj.MySchemaTitle_ == "v"  # named like classes


def test_snake_case_keeps_the_json_keys(build):
    schema = {
        "type": "object",
        "properties": {"streetAddress": {"type": "string"}, "HTTPStatus2": {"type": "integer"}},
    }
    obj = build(schema, snake_case=True).RootObject(street_address="x", http_status_2=200)
    assert obj.as_dict() == {"streetAddress": "x", "HTTPStatus2": 200}
    assert build(schema).RootObject(streetAddress="x").streetAddress == "x"


def test_root_name(build):
    assert hasattr(build(PERSON, root_name="human being"), "HumanBeing")


def test_bare_definition_names_are_accepted_as_refs(build):
    schema = {
        "definitions": {
            "Page": {"type": "object", "properties": {"next": {"$ref": "Page"}}},
            "List": {"type": "object", "properties": {"page": {"$ref": "Page"}}},
        }
    }
    m = build(schema)
    assert isinstance(m.List.from_dict({"page": {"next": {}}}).page.next, m.Page)


def test_external_refs_are_left_untyped(build):
    schema = {"type": "object", "properties": {"a": {"$ref": "other.json#/definitions/a"}}}
    with pytest.warns(UserWarning, match=r"other\.json"):
        m = build(schema)
    m.RootObject(a=object())


@pytest.mark.parametrize(
    ("schema", "message"),
    [
        ([], "must be a JSON object"),
        ({"definitions": []}, "'definitions' must be a JSON object"),
        ({"type": "object"}, "nothing to generate"),
        ({"type": "object", "properties": {"a": {"$ref": "#/definitions/a"}}}, "unresolvable"),
        ({"definitions": {"a": {"allOf": [{"$ref": "#/definitions/a"}, {}]}}}, "circular"),
    ],
)
def test_invalid_schemas(schema, message):
    with pytest.raises(SchemaError, match=message):
        generate(schema)


def test_source_is_mentioned_in_the_header():
    assert "from person.json." in generate(PERSON, source="person.json").splitlines()[0]
    assert " from " not in generate(PERSON, source='a"b.json').splitlines()[0]
    assert " from " not in generate(PERSON).splitlines()[0]


def test_custom_template(tmp_path):
    template = tmp_path / "names.jinja"
    template.write_text("{% for model in classes %}{{ model.name }} {% endfor %}")
    assert generate(PERSON, template=template) == "Address Person\n"
