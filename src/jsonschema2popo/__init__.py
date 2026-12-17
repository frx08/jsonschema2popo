"""Generate plain Python classes from a JSON Schema."""

from ._version import __version__
from .generator import SchemaError, generate
from .jsonschema2popo import JsonSchema2Popo

__all__ = ["JsonSchema2Popo", "SchemaError", "__version__", "generate"]
