from __future__ import annotations

import sys
from types import ModuleType
from typing import Any

import pytest

from jsonschema2popo import generate


@pytest.fixture
def build(monkeypatch):
    """Generate the module of a schema and import it; its source code is in ``_code``."""

    def _build(schema: dict[str, Any], **options: Any) -> ModuleType:
        code = generate(schema, **options)
        module = ModuleType("generated")
        monkeypatch.setitem(sys.modules, "generated", module)  # dataclasses look it up
        exec(compile(code, "<generated>", "exec"), module.__dict__)
        module._code = code
        return module

    return _build
