# Changelog

## 1.0.0

A rewrite. The command line is compatible with 0.x; the generated classes are not
(see "Changed").

### Added

- `from_dict()` on every class, next to `as_dict()`, plus `__eq__` and `__repr__`.
- Type hints in the generated code, which passes `mypy --strict`.
- Named enums (`definitions` with an `enum`) become `enum.Enum` classes (#12, #9).
- Inline objects and arrays of inline objects become classes of their own.
- `$defs`, `allOf` (properties are merged), nullable types (`["string", "null"]`,
  `oneOf`/`anyOf` with `null`), recursive schemas, `$ref` to any place in the document.
- Property names that are not valid in Python (`my-prop`, `class`, `1st`) are adapted,
  and the JSON keys are kept when reading and writing.
- Schema descriptions become docstrings.
- Options `--snake-case`, `--root-name`, `--template`, `--version`; `-` reads the schema
  from stdin or writes the module to stdout.
- A Python interface: `jsonschema2popo.generate(schema)`.
- Tests, continuous integration, type hints (`py.typed`).

### Changed

- Python 3.10 or later is needed to run the tool.
- The only dependency is Jinja2 3.1.6 or later; networkx is gone (#8, #11).
- Class names are converted to PascalCase (`brandData` becomes `BrandData`).
- The constructor validates its arguments like the setters do.
- A `number` property accepts integers too, an `integer` property rejects booleans.
- Inline enums are checked against a tuple of allowed values (`Item.SIZE_VALUES`)
  rather than a private `enum.Enum`, so any value works and the result is always
  JSON-serializable (#7).
- Definitions that are not objects (`{"type": "number", "minimum": 0}`) and objects
  without properties no longer produce empty classes: the properties that refer to
  them get the plain type (`float`, `dict`).
- The `_types_map` and `_formats_map` class attributes are no longer generated.

### Fixed

- Setting a property with an inline enum stored the value in the wrong attribute (#2).
- Schemas without `definitions`, and schemas with only `definitions`, failed (#8).
- Objects without properties produced a module with a syntax error (#6).
- The order of the classes changed from one run to the next (#4).
- String defaults containing quotes produced invalid code.

## 0.12 and earlier

See the [commit history](https://github.com/frx08/jsonschema2popo/commits/main).
