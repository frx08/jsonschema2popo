from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from jsonschema2popo import generate


@pytest.fixture
def build():
    """Generate the module of a schema and return its namespace, with the code as ``_code``."""

    def _build(schema: dict[str, Any], **options: Any) -> SimpleNamespace:
        code = generate(schema, **options)
        namespace: dict[str, Any] = {"__name__": "generated"}
        exec(compile(code, "<generated>", "exec"), namespace)
        return SimpleNamespace(_code=code, **namespace)

    return _build
