"""Required properties, additional properties, formats, unions, maps, validate, file refs."""

from __future__ import annotations

import copy
import dataclasses
import datetime
import json
import uuid

import pytest

from jsonschema2popo import SchemaError, generate

STYLES = ["classes", "dataclasses"]

SHOP = {
    "title": "Order",
    "definitions": {
        "status": {"enum": ["new", "paid"]},
        "card": {
            "type": "object",
            "required": ["number"],
            "additionalProperties": False,
            "properties": {
                "number": {"type": "string"},
                "expires": {"format": "date", "type": "string"},
            },
        },
        "cash": {
            "type": "object",
            "required": ["amount"],
            "additionalProperties": False,
            "properties": {"amount": {"type": "number"}},
        },
        "item": {
            "type": "object",
            "required": ["sku"],
            "properties": {
                "sku": {"type": "string"},
                "quantity": {"type": "integer", "default": 1},
                "size": {"type": "string", "enum": ["S", "M"]},
            },
        },
        "tag": {
            "type": "object",
            "properties": {"label": {"type": "string"}},
            "additionalProperties": {"$ref": "#/definitions/tag"},
        },
    },
    "type": "object",
    "required": ["id", "items"],
    "properties": {
        "id": {"type": "string", "format": "uuid"},
        "created": {"type": "string", "format": "date-time"},
        "at": {"type": "string", "format": "time"},
        "status": {"$ref": "#/definitions/status", "default": "new"},
        "items": {"type": "array", "items": {"$ref": "#/definitions/item"}},
        "payment": {
            "oneOf": [
                {"$ref": "#/definitions/card"},
                {"$ref": "#/definitions/cash"},
                {"type": "string"},
            ]
        },
        "ref": {"type": ["string", "integer"]},
        "number": {"type": ["number", "null", "boolean"]},
        "tags": {"type": "object", "additionalProperties": {"$ref": "#/definitions/tag"}},
        "history": {
            "type": "object",
            "additionalProperties": {"type": "array", "items": {"$ref": "#/definitions/status"}},
        },
        "grid": {
            "type": "array",
            "items": {"type": "array", "items": {"$ref": "#/definitions/item"}},
        },
        "scores": {"type": "object", "additionalProperties": {"type": "integer"}},
        "choice": {
            "anyOf": [{"$ref": "#/definitions/item"}, {"type": "integer"}, {"type": "null"}]
        },
    },
}
ORDER = {
    "id": "12345678-1234-5678-1234-567812345678",
    "created": "2024-05-06T07:08:09+00:00",
    "at": "07:08:09",
    "status": "paid",
    "items": [
        {"sku": "a", "quantity": 2, "size": "M", "note": "gift"},
        {"sku": "b", "quantity": 1},
    ],
    "payment": {"amount": 9.5},
    "ref": 7,
    "number": 1.5,
    "tags": {"x": {"label": "X", "child": {"label": "child"}}},
    "history": {"monday": ["new", "paid"]},
    "grid": [[{"sku": "c", "quantity": 1}], []],
    "scores": {"a": 1},
    "choice": {"sku": "d", "quantity": 1},
    "extra": {"anything": [1, 2]},
}


@pytest.fixture(params=STYLES)
def shop(request, build):
    return build(SHOP, style=request.param)


def test_round_trip(shop):
    order = shop.Order.from_dict(json.loads(json.dumps(ORDER)))
    assert order.id == uuid.UUID(ORDER["id"])
    assert order.created == datetime.datetime(2024, 5, 6, 7, 8, 9, tzinfo=datetime.timezone.utc)
    assert order.at == datetime.time(7, 8, 9)
    assert order.status is shop.Status.PAID
    assert isinstance(order.payment, shop.Cash)
    assert isinstance(order.choice, shop.Item)
    assert order.history == {"monday": [shop.Status.NEW, shop.Status.PAID]}
    assert order.tags["x"].additional_properties["child"].label == "child"
    assert order.grid[0][0].sku == "c"
    assert order.items[0].additional_properties == {"note": "gift"}
    assert order.additional_properties == {"extra": {"anything": [1, 2]}}
    assert json.loads(json.dumps(order.as_dict())) == ORDER
    assert shop.Order.from_dict(order.as_dict()) == order
    order.validate()


def test_union_takes_the_first_class_that_fits(shop):
    def payment(value):
        return shop.Order.from_dict({**ORDER, "payment": value}).payment

    assert isinstance(payment({"number": "4242", "expires": "2030-01-31"}), shop.Card)
    assert payment({"number": "4242", "expires": "2030-01-31"}).expires == datetime.date(
        2030, 1, 31
    )
    assert payment("on delivery") == "on delivery"
    with pytest.raises(ValueError, match=r"payment: not Card \(.*\), not Cash \(.*\)"):
        payment({"iban": "x"})
    with pytest.raises(TypeError, match=r"payment must be Card \| Cash \| str"):
        payment(5)
    order = shop.Order.from_dict({**ORDER, "ref": "abc", "number": True, "choice": 3})
    assert (order.ref, order.number, order.choice) == ("abc", True, 3)
    with pytest.raises(TypeError, match=r"ref must be str \| int"):
        shop.Order.from_dict({**ORDER, "ref": True})
    with pytest.raises(TypeError, match="ref must be"):
        shop.Order.from_dict({**ORDER, "ref": 1.5})


@pytest.mark.parametrize(
    ("change", "error", "message"),
    [
        ({"items": [{"sku": "a"}, {"sku": 5}]}, TypeError, r"^items\[1\]: sku must be str$"),
        ({"items": [{"sku": "a"}, 5]}, TypeError, r"^items\[1\]: expected an object, not int$"),
        ({"items": {"sku": "a"}}, TypeError, r"^items must be list$"),
        ({"items": [{}]}, ValueError, r"^items\[0\]: sku is required$"),
        ({"items": [{"sku": "a", "size": "XL"}]}, ValueError, r"^items\[0\]: size must be one of"),
        ({"items": None}, ValueError, r"^items is required$"),
        ({"grid": [[], [{"sku": "a"}, {"sku": None}]]}, ValueError, r"^grid\[1\]\[1\]: sku is req"),
        ({"grid": [5]}, TypeError, r"^grid\[0\] must be list$"),
        ({"tags": {"x": {"label": 1}}}, TypeError, r"^tags\['x'\]: label must be str$"),
        (
            {"tags": {"x": {"deep": {"label": 1}}}},
            TypeError,
            r"^tags\['x'\]: additional_properties\['deep'\]: label must be str$",
        ),
        ({"tags": {"x": {"deep": 1}}}, TypeError, r"^tags\['x'\]: additional_properties\['deep'\]"),
        ({"scores": {"a": "1"}}, TypeError, r"^scores\['a'\] must be int$"),
        ({"history": {"monday": ["lost"]}}, ValueError, "'lost' is not a valid Status"),
        ({"payment": {"amount": 1, "tip": 1}}, ValueError, r"tip is not a property of Cash"),
        ({"id": "not-a-uuid"}, ValueError, "badly formed"),
        ({"id": 5}, TypeError, "expected UUID or str, not int"),
        ({"created": "yesterday"}, ValueError, "Invalid isoformat"),
    ],
)
def test_errors_say_where(shop, change, error, message):
    with pytest.raises(error, match=message):
        shop.Order.from_dict({**ORDER, **change})


def test_from_dict_needs_a_dict(shop):
    with pytest.raises(TypeError, match="expected an object, not list"):
        shop.Order.from_dict([])


def test_required_is_not_enforced_by_the_constructor_but_by_validate(shop):
    order = shop.Order()
    with pytest.raises(ValueError, match=r"^id is required$"):
        order.validate()
    order.id = uuid.uuid4()
    order.items = [shop.Item()]
    with pytest.raises(ValueError, match=r"^items\[0\]: sku is required$"):
        order.validate()
    order.items[0].sku = "a"
    order.validate()


def test_validate_finds_what_was_changed_in_place(shop):
    order = shop.Order.from_dict(copy.deepcopy(ORDER))
    order.items.append("not an item")
    with pytest.raises(TypeError, match=r"^items\[2\] must be Item$"):
        order.validate()
    order.items.pop()
    order.tags["x"].additional_properties["child"].additional_properties["bad"] = 1
    with pytest.raises(TypeError, match=r"^tags\['x'\]: additional_properties\['child'\]: add"):
        order.validate()
    del order.tags["x"].additional_properties["child"].additional_properties["bad"]
    order.payment = shop.Cash()
    with pytest.raises(ValueError, match=r"^payment: amount is required$"):
        order.validate()
    order.payment = shop.Cash(amount=1)
    order.scores["b"] = "2"
    with pytest.raises(TypeError, match=r"^scores\['b'\] must be int$"):
        order.validate()


def test_dates_and_uuids_accept_objects_and_text(shop):
    moment = datetime.datetime(2024, 1, 2, 3, 4, 5)
    order = shop.Order(id=uuid.UUID(ORDER["id"]), created=moment)
    assert order.as_dict()["created"] == "2024-01-02T03:04:05"
    order = shop.Order(id=ORDER["id"], created="2024-01-02T03:04:05Z")
    assert order.id == uuid.UUID(ORDER["id"])
    assert order.created == moment.replace(tzinfo=datetime.timezone.utc)
    with pytest.raises(TypeError, match="expected date or str, not datetime"):
        shop.Card(expires=moment)  # a datetime is not a date


def test_no_formats_keeps_strings(build):
    m = build(SHOP, formats=False)
    order = m.Order.from_dict(copy.deepcopy(ORDER))
    assert order.id == ORDER["id"] and order.created == ORDER["created"]
    assert "import datetime" not in m._code and "_parse" not in m._code


@pytest.mark.parametrize("style", STYLES)
def test_additional_properties(build, style):
    def model(additional):
        schema = {"type": "object", "properties": {"a": {"type": "string"}}}
        if additional is not None:
            schema["additionalProperties"] = additional
        return build(schema, style=style).RootObject

    for additional in (None, True, {}):
        cls = model(additional)
        obj = cls.from_dict({"a": "x", "b": [1]})
        assert obj.additional_properties == {"b": [1]} and obj.as_dict() == {"a": "x", "b": [1]}
        assert cls(additional_properties={"c": 1}).as_dict() == {"c": 1}
        assert cls().additional_properties == {}
        assert cls().additional_properties is not cls().additional_properties

    closed = model(False)
    assert not hasattr(closed(), "additional_properties")
    with pytest.raises(ValueError, match=r"^b is not a property of RootObject$"):
        closed.from_dict({"a": "x", "b": 1})

    typed = model({"type": "string", "format": "date"})
    obj = typed.from_dict({"a": "x", "b": "2024-01-02"})
    assert obj.additional_properties == {"b": datetime.date(2024, 1, 2)}
    assert obj.as_dict() == {"a": "x", "b": "2024-01-02"}
    with pytest.raises(TypeError, match="expected date or str"):
        typed.from_dict({"b": 1})

    numbers = model({"type": "integer"})
    with pytest.raises(TypeError, match=r"^additional_properties\['b'\] must be int$"):
        numbers.from_dict({"b": "1"})

    # patternProperties make additionalProperties: false less strict than it looks
    schema = {
        "type": "object",
        "properties": {"a": {"type": "string"}, "additional_properties": {"type": "integer"}},
        "patternProperties": {"^x-": {}},
        "additionalProperties": False,
    }
    obj = build(schema, style=style).RootObject.from_dict(
        {"x-custom": 1, "additional_properties": 2}
    )
    assert obj.additional_properties == 2 and obj.additional_properties_2 == {"x-custom": 1}


def test_all_of_merges_required(build):
    schema = {
        "definitions": {
            "named": {"type": "object", "required": ["name"], "properties": {"name": {}}},
            "pet": {
                "allOf": [{"$ref": "#/definitions/named"}],
                "required": ["legs"],
                "properties": {"legs": {"type": "integer"}},
            },
        }
    }
    m = build(schema)
    with pytest.raises(ValueError, match="name is required"):
        m.Pet.from_dict({"legs": 4})
    with pytest.raises(ValueError, match="legs is required"):
        m.Pet.from_dict({"name": "Rex"})


def test_unions_that_cannot_be_checked_are_untyped(build):
    schema = {
        "definitions": {"color": {"enum": ["red"]}},
        "type": "object",
        "properties": {
            "a": {"anyOf": [{"$ref": "#/definitions/color"}, {"type": "integer"}]},
            "b": {"oneOf": [{"type": "string", "format": "date"}, {"type": "integer"}]},
            "c": {"oneOf": [{"type": "array", "items": {"type": "string"}}, {"type": "object"}]},
            "d": {"oneOf": [{"type": "string"}, {"type": "string", "maxLength": 3}]},
        },
    }
    m = build(schema)
    obj = m.RootObject(a=object(), b="2024-01-02", c=[1], d="x")
    assert obj.b == "2024-01-02"  # inside a union a date stays a string
    obj.c = {"a": 1}
    for name, value in [("b", 1.5), ("c", "x"), ("d", 1)]:
        with pytest.raises(TypeError):
            setattr(obj, name, value)


def test_dataclasses_style(build):
    m = build(SHOP, style="dataclasses", snake_case=True)
    assert dataclasses.is_dataclass(m.Order)
    assert "@property" not in m._code
    item = m.Item(sku="a")
    assert item == m.Item(sku="a") and item != m.Item(sku="b")
    assert repr(item) == "Item(sku='a', quantity=1, size=None, additional_properties={})"
    assert m.Order().status is m.Status.NEW
    assert m.Order(status="paid").status is m.Status.PAID  # converted when created
    with pytest.raises(TypeError, match="sku must be str"):
        m.Item(sku=1)
    with pytest.raises(ValueError, match="size must be one of"):
        m.Item(size="XL")
    item.sku = 1  # assignments are not checked ...
    with pytest.raises(TypeError, match="sku must be str"):
        item.validate()  # ... until validate() is called


def test_dataclasses_with_awkward_names(build):
    schema = {
        "type": "object",
        "properties": {
            "field": {"type": "string"},
            "dataclasses": {"type": "string"},
            "uuid": {"type": "string", "format": "uuid"},
            "datetime": {"type": "string", "format": "date-time"},
            "": {"type": "string"},
        },
    }
    data = {
        "field": "a",
        "dataclasses": "b",
        "uuid": ORDER["id"],
        "datetime": "2024-01-02T03:04:05",
        "": "c",
    }
    for style in STYLES:
        m = build(schema, style=style)
        assert "import datetime as _datetime" in m._code and "import uuid as _uuid" in m._code
        obj = m.RootObject.from_dict(data)
        assert isinstance(obj.uuid, uuid.UUID) and isinstance(obj.datetime, datetime.datetime)
        assert obj.as_dict() == data


def test_invalid_style():
    with pytest.raises(ValueError, match="style must be one of"):
        generate(SHOP, style="attrs")


def test_refs_to_other_files(build, tmp_path):
    (tmp_path / "common").mkdir()
    (tmp_path / "common" / "address.json").write_text(
        json.dumps(
            {
                "type": "object",
                "properties": {
                    "city": {"type": "string"},
                    "country": {"$ref": "#/definitions/country"},
                    "geo": {"$ref": "geo.json"},
                    "owner": {"$ref": "../person.json#/definitions/person"},
                },
                "definitions": {"country": {"enum": ["IT", "FR"]}},
            }
        )
    )
    (tmp_path / "common" / "geo.json").write_text(
        json.dumps({"type": "object", "properties": {"lat": {"type": "number"}}})
    )
    schema = {
        "definitions": {
            "person": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "home": {"$ref": "common/address.json"},
                    "country": {"$ref": "common/address.json#/definitions/country"},
                },
            }
        },
        "type": "object",
        "properties": {"boss": {"$ref": "#/definitions/person"}},
    }
    (tmp_path / "person.json").write_text(json.dumps(schema))
    m = build(schema, base_path=tmp_path / "person.json")
    data = {"name": "Ada", "home": {"city": "Rome", "country": "IT", "geo": {"lat": 41.9}}}
    data["home"]["owner"] = {"name": "Bob", "country": "FR"}
    person = m.Person.from_dict(data)
    assert isinstance(person.home, m.Address) and isinstance(person.home.geo, m.Geo)
    assert person.home.country is m.Country.IT
    assert type(person.home.owner) is m.Person  # the file refers back to the schema
    assert person.as_dict() == data

    # Without the path of the schema, and for what is not a file, the value is untyped.
    with pytest.warns(UserWarning, match="common/address.json"):
        build(schema)
    for ref in ("missing.json", "https://example.com/schema.json", "#anchor"):
        with pytest.warns(UserWarning, match="unsupported"):
            build({"type": "object", "properties": {"a": {"$ref": ref}}}, base_path=tmp_path / "s")

    (tmp_path / "broken.json").write_text("{")
    with pytest.raises(SchemaError, match="cannot read"):
        build(
            {"type": "object", "properties": {"a": {"$ref": "broken.json"}}},
            base_path=tmp_path / "s",
        )
    with pytest.raises(SchemaError, match="unresolvable"):
        build(
            {"type": "object", "properties": {"a": {"$ref": "common/geo.json#/definitions/x"}}},
            base_path=tmp_path / "s",
        )
