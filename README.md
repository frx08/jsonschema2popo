# jsonschema2popo

[![CI](https://github.com/frx08/jsonschema2popo/actions/workflows/ci.yml/badge.svg)](https://github.com/frx08/jsonschema2popo/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/jsonschema2popo)](https://pypi.org/project/jsonschema2popo/)
[![Python 3.10+](https://raw.githubusercontent.com/frx08/jsonschema2popo/main/.github/badges/python.svg)](pyproject.toml)
[![License: MIT](https://raw.githubusercontent.com/frx08/jsonschema2popo/main/.github/badges/license.svg)](LICENSE.txt)

Generate plain Python classes ("Plain Old Python Objects") from a JSON Schema.

The output is one readable, typed module that needs nothing but the standard library:
classes with checked properties, `from_dict()` and `as_dict()` to read and write JSON,
and `validate()`. You can commit it, read it, and step through it in a debugger.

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

order = Order.from_dict(json.loads(text))

order.placed  # datetime(2026, 12, 17, 10, 30, tzinfo=timezone.utc)
order.status  # Status.NEW, the default in the schema
order.ship_to.zip_code  # "00100", from the JSON key "zipCode"
order.items[0].quantity  # 1
order.items.append(Item(sku="B-2", size="L"))

json.dumps(order.as_dict())
```

Mistakes are reported with the place where they are:

```python
order.id = "42"  # TypeError: id must be int
order.status = "lost"  # ValueError: 'lost' is not a valid Status
Item(size="XL")  # ValueError: size must be one of ('S', 'M', 'L')

Order.from_dict({"id": 1, "items": [{"sku": "A-1"}, {"sku": 7}]})
# TypeError: items[1]: sku must be str
Order.from_dict({"id": 1, "items": [{}]})  # ValueError: items[0]: sku is required
Order.from_dict({"id": 1, "shipTo": {"country": "IT"}})
# ValueError: ship_to: country is not a property of Address

order.items.append("oops")  # lists are not checked when you change them ...
order.validate()  # ... TypeError: items[2] must be Item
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
jsonschema2popo [options] schema
```

| Option | Meaning |
| --- | --- |
| `schema` | Path of the JSON Schema file, or `-` for stdin. |
| `-o`, `--output-file` | Path of the generated module, or `-` for stdout. Default: `model.py`. |
| `-r`, `--root-name` | Class name of the root object. Default: the schema `title`, or `RootObject`. |
| `-s`, `--snake-case` | Convert property names to snake_case. The JSON keys do not change. |
| `--style` | `classes` (default) or `dataclasses`, see below. |
| `--no-formats` | Keep `date-time`, `date`, `time` and `uuid` strings as `str`. |
| `--check` | Write nothing; exit with status 1 if the output file is not up to date. For CI and pre-commit. |
| `-t`, `--template` | A Jinja template to use instead of the [built-in one](src/jsonschema2popo/templates/module.py.jinja). |

From Python:

```python
from jsonschema2popo import generate

code = generate(schema_dict, snake_case=True, style="dataclasses")
```

### Dataclasses

`--style dataclasses` writes the same classes as dataclasses: shorter, with the
`__eq__` and `__repr__` of dataclasses, and the same `from_dict()`, `as_dict()` and
`validate()`.

```python
@dataclasses.dataclass
class Item:
    SIZE_VALUES = ("S", "M", "L")

    sku: str | None = None
    """Stock keeping unit."""
    quantity: int | None = 1
    unit_price: float | None = None
    size: str | None = None
```

The difference is when values are checked: a dataclass is checked when it is created
and when you call `validate()`, not at each assignment.

## How the schema is mapped

| JSON Schema | Python |
| --- | --- |
| object with `properties` | a class; inline objects are named after their parent (`OrderShipTo`) |
| object without `properties` | `dict`, or `dict[str, X]` if `additionalProperties` gives the type |
| `string`, `integer`, `number`, `boolean` | `str`, `int`, `float`, `bool` |
| `string` with format `date-time`, `date`, `time`, `uuid` | `datetime`, `date`, `time`, `UUID`; the text form is accepted too |
| `array` | `list`, with the items checked when `items` gives their type |
| `enum` in `definitions` / `$defs` | an `enum.Enum` class; the raw values are accepted too |
| `enum` on a property | a tuple of allowed values on the class (`SIZE_VALUES`) |
| `$ref` | the class or type it points to, in the schema or in another file |
| `allOf` | one class with the properties of all the members |
| `oneOf` / `anyOf`, `["string", "integer"]` | a union (`Card \| Cash \| str`) |
| `["string", "null"]`, `oneOf` / `anyOf` with `null` | the non-null type |
| `required` | checked by `from_dict()` and `validate()` |
| `additionalProperties` | see below |
| `default` | default value of the constructor argument |
| `description` | docstring |

What you should know:

- **Every constructor argument is optional**, and `None` means "not set": such
  properties are left out of `as_dict()`. `required` is checked when a document is
  loaded with `from_dict()` and by `validate()`, so that an object can be built step
  by step.
- **Properties that are not in the schema are kept** in `additional_properties` and
  written back by `as_dict()`, so loading and saving a document loses nothing. With
  `"additionalProperties": false`, `from_dict()` raises an error instead.
- **Defaults are written out**: a property with a `default` in the schema has that
  value from the start, so it appears in `as_dict()` even if the document did not
  have it.
- **Dates are written in ISO 8601**: `2026-12-17T10:30:00Z` is read as UTC and written
  as `2026-12-17T10:30:00+00:00`.
- **A union takes the first class that fits.** For `oneOf: [Card, Cash]`, a dict is
  loaded as `Card` if `Card.from_dict()` accepts it, otherwise as `Cash`. Only the
  outer type of each member is checked, and a union with an enum is left untyped.
- **The generated code passes `mypy --strict`** and is laid out like Black at 100
  columns; very long names can still give lines that your formatter will rewrap.

### JSON Schema versions

The generator reads the keywords above wherever they appear, so it works with schemas
written for draft 4, 6, 7, 2019-09 and 2020-12. It is tested on real schemas from
[SchemaStore](https://www.schemastore.org/) and on thousands of random ones.

### Not supported

- References to URLs, `$anchor` and `$dynamicRef`: the property is left untyped and a
  warning is printed.
- Other validation keywords (`minimum`, `maxLength`, `pattern`, `const`,
  `patternProperties`, `if`/`then`, and so on). The classes check types, enums and
  required properties; to validate documents against the whole schema, use a
  validator such as [jsonschema](https://pypi.org/project/jsonschema/).
- Tuples (`prefixItems`, or `items` with several schemas) are plain lists.

## Upgrading from 0.x

Version 1.0 is a rewrite and the generated classes changed: see the
[changelog](CHANGELOG.md). The command line accepts the same arguments as before.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## Related projects

[JSONSchema2PoPo2](https://github.com/MikeDombo/JSONSchema2PoPo2) started as a fork of
this project and also generates JavaScript and Go.

## License

[MIT](LICENSE.txt)
