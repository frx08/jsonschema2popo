"""Run the generator on real-world schemas.

The schemas are downloaded by tests/corpus/fetch.py; the tests are skipped without them.
"""

from __future__ import annotations

import json
import subprocess
import sys
import warnings
from pathlib import Path
from types import ModuleType

import pytest

from jsonschema2popo import generate

CORPUS = Path(__file__).parent / "corpus"
SOURCES = [source["name"] for source in json.loads((CORPUS / "sources.json").read_text())]
STYLES = ["classes", "dataclasses"]


@pytest.fixture(scope="module")
def output(tmp_path_factory):
    return tmp_path_factory.mktemp("corpus")


def schema_path(name: str) -> Path:
    path = CORPUS / "schemas" / name
    if not path.is_file():
        pytest.skip("run tests/corpus/fetch.py to download the schemas")
    return path


@pytest.mark.parametrize("style", STYLES)
@pytest.mark.parametrize("name", SOURCES)
def test_generated_module_works(name, style, output):
    path = schema_path(name)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # references to URLs are left untyped
        code = generate(json.loads(path.read_text()), style=style, snake_case=True, base_path=path)
    module_name = f"{path.stem.replace('-', '_').replace('.', '_')}_{style}"
    (output / f"{module_name}.py").write_text(code)
    module = ModuleType(module_name)
    sys.modules[module_name] = module
    exec(compile(code, module_name, "exec"), module.__dict__)
    for cls in [value for value in vars(module).values() if hasattr(value, "from_dict")]:
        obj = cls()
        repr(obj)
        try:
            assert cls.from_dict(json.loads(json.dumps(obj.as_dict()))) == obj
        except ValueError as error:  # an empty object lacks the required properties
            assert "is required" in str(error)


def test_generated_modules_pass_mypy_strict(output):
    """Must run after the tests that write the modules."""
    pytest.importorskip("mypy")
    files = sorted(str(path) for path in output.glob("*.py"))
    if not files:
        pytest.skip("run tests/corpus/fetch.py to download the schemas")
    result = subprocess.run(
        [sys.executable, "-m", "mypy", "--strict", "--no-error-summary", *files],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout[-3000:]
