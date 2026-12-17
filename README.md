# jsonschema2popo

[![CI](https://github.com/frx08/jsonschema2popo/actions/workflows/ci.yml/badge.svg)](https://github.com/frx08/jsonschema2popo/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/jsonschema2popo)](https://pypi.org/project/jsonschema2popo/)
[![Python](https://img.shields.io/pypi/pyversions/jsonschema2popo)](https://pypi.org/project/jsonschema2popo/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE.txt)

Generate plain Python classes ("Plain Old Python Objects") from a JSON Schema.

The output is one readable module with no dependencies: ordinary classes with typed,
validated properties and `as_dict()` / `from_dict()` to go to and from JSON. You can
commit it, read it, and step through it in a debugger.

## Installation

```
pip install jsonschema2popo
```

Python 3.10 or later.

## Example

Given [`examples/schema.json`](examples/schema.json), an order with a status, an address
and a list of items:

```
jsonschema2popo --snake-case -o model.py examples/schema.json
```

writes [`examples/model.py`](examples/model.py), which you use like this:

```python
import json
from model import Address, Item, Order, Status

order = Order(id=42, ship_to=Address(city="Rome", zip_code="00100"))
order.items = [Item(sku="A-1", unit_price=9.5, size="M")]

order.status  # Status.NEW, the default in the schema
json.dumps(order.as_dict())
# {"id": 42, "status": "new", "shipTo": {"city": "Rome", "zipCode": "00100"},
#  "items": [{"sku": "A-1", "quantity": 1, "unit-price": 9.5, "size": "M"}]}

Order.from_dict(order.as_dict()) == order  # True

order.id = "42"  # TypeError: id must be int
order.status = "lost"  # ValueError: 'lost' is not a valid Status
Item(size="XL")  # ValueError: size must be one of ('S', 'M', 'L')
```

A generated property looks like this:

```python
class Item:
    SIZE_VALUES = ("S", "M", "L")

    @property
    def sku(self) -> str | None:
        """Stock keeping unit."""
        return self._sku

    @sku.setter
    def sku(self, value: str | None) -> None:
        if value is not None and not isinstance(value, str):
            raise TypeError("sku must be str")
        self._sku = value
```

## Usage

```
jsonschema2popo [-o FILE] [-r NAME] [-s] [-t FILE] schema
```

| Option | Meaning |
| --- | --- |
| `schema` | Path of the JSON Schema file, or `-` for stdin. |
| `-o`, `--output-file` | Path of the generated module, or `-` for stdout. Default: `model.py`. |
| `-r`, `--root-name` | Class name of the root object. Default: the schema `title`, or `RootObject`. |
| `-s`, `--snake-case` | Convert property names to snake_case. The JSON keys do not change. |
| `-t`, `--template` | A Jinja template to use instead of the [built-in one](src/jsonschema2popo/templates/module.py.jinja). |

From Python:

```python
from jsonschema2popo import generate

code = generate(schema_dict, snake_case=True)
```

## How the schema is mapped

| JSON Schema | Python |
| --- | --- |
| object with `properties` | a class; inline objects are named after their parent (`OrderShipTo`) |
| object without `properties` | `dict` |
| `string`, `integer`, `number`, `boolean` | `str`, `int`, `float`, `bool` |
| `array` | `list`, with the items checked when `items` gives their type |
| `enum` in `definitions` / `$defs` | an `enum.Enum` class; setters also accept the raw values |
| `enum` on a property | a tuple of allowed values on the class (`SIZE_VALUES`) |
| `$ref` | the class or type it points to, anywhere in the same document |
| `allOf` | one class with the properties of all the members |
| `["string", "null"]`, `oneOf`/`anyOf` with `null` | the non-null type |
| other `oneOf` / `anyOf`, no `type` | untyped (`Any`) |
| `default` | default value of the constructor argument |
| `description` | docstring |

Every property is optional and can be `None`, which means "not set": such properties
are left out of `as_dict()`.

### Not supported

- References to other files or URLs: the property is left untyped and a warning is printed.
- Validation keywords (`required`, `minimum`, `pattern`, `format`, `additionalProperties`
  and so on). The classes check types and enums only; to validate documents against
  the whole schema, use a validator such as
  [jsonschema](https://pypi.org/project/jsonschema/).

## Upgrading from 0.x

Version 1.0 is a rewrite and the generated classes changed: see the
[changelog](CHANGELOG.md). The command line accepts the same arguments as before.

## Development

```
pip install -e ".[dev]"
pytest
ruff check . && ruff format --check . && mypy
```

After changing the generator, refresh the example:

```
jsonschema2popo --snake-case -o examples/model.py examples/schema.json
```

## Related projects

[JSONSchema2PoPo2](https://github.com/MikeDombo/JSONSchema2PoPo2) started as a fork of
this project and also generates JavaScript and Go.

## License

[MIT](LICENSE.txt)
