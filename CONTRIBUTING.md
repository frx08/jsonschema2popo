# Contributing

Bug reports and pull requests are welcome.

## Reporting a bug

Open an issue with the smallest schema that shows the problem, the command you ran,
and what you expected in the generated code. The version is printed by
`jsonschema2popo --version`.

## Setting up

```
git clone https://github.com/frx08/jsonschema2popo
cd jsonschema2popo
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
```

## Before opening a pull request

```
pytest                      # tests, including the property-based ones
pytest --cov                # the same, with the coverage report
ruff check . && ruff format --check .
mypy
```

If you changed the generated code, also refresh the example and check it:

```
jsonschema2popo --snake-case -o examples/model.py examples/schema.json
mypy --strict examples/model.py
```

Continuous integration runs the same commands on Python 3.10 to 3.14, plus two
slower checks that you can run yourself:

```
python tests/corpus/fetch.py && pytest tests/test_corpus.py    # real-world schemas
HYPOTHESIS_MAX_EXAMPLES=1000 pytest tests/test_fuzz.py         # more random schemas
```

## Where things are

| File | Role |
| --- | --- |
| `src/jsonschema2popo/parser.py` | reads the schema into enums and classes |
| `src/jsonschema2popo/codegen.py` | writes the checks and conversions of each property |
| `src/jsonschema2popo/templates/module.py.jinja` | lays out the generated module |
| `src/jsonschema2popo/naming.py` | turns JSON names into Python identifiers |
| `tests/test_regressions.py` | one test per bug reported against the 0.x versions |

A bug fix needs a test that fails without it. A new feature needs a line in
`CHANGELOG.md` and, if it changes what a schema maps to, in the table of the README.
