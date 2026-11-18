"""Tiny JSON-schema checker for the subset the agent uses (object, array, string, integer, number, boolean, enum)."""

from __future__ import annotations


class SchemaError(ValueError):
    pass


def check(obj, schema: dict, path: str = "$") -> None:
    t = schema.get("type")
    if "enum" in schema and obj not in schema["enum"]:
        raise SchemaError(f"{path}: {obj!r} not in {schema['enum']}")
    if t == "object":
        if not isinstance(obj, dict):
            raise SchemaError(f"{path}: expected object")
        for key in schema.get("required", []):
            if key not in obj:
                raise SchemaError(f"{path}: missing {key!r}")
        props = schema.get("properties", {})
        for key, value in obj.items():
            if key in props:
                check(value, props[key], f"{path}.{key}")
    elif t == "array":
        if not isinstance(obj, list):
            raise SchemaError(f"{path}: expected array")
        item_schema = schema.get("items")
        if item_schema:
            for i, item in enumerate(obj):
                check(item, item_schema, f"{path}[{i}]")
    elif t == "string":
        if not isinstance(obj, str):
            raise SchemaError(f"{path}: expected string")
    elif t == "integer":
        if not (isinstance(obj, int) and not isinstance(obj, bool)):
            raise SchemaError(f"{path}: expected integer")
    elif t == "number":
        if not (isinstance(obj, (int, float)) and not isinstance(obj, bool)):
            raise SchemaError(f"{path}: expected number")
    elif t == "boolean":
        if not isinstance(obj, bool):
            raise SchemaError(f"{path}: expected boolean")


def obj(properties: dict, required: list[str] | None = None) -> dict:
    """Object schema in the strict form structured outputs expects."""
    return {
        "type": "object",
        "properties": properties,
        "required": required if required is not None else list(properties),
        "additionalProperties": False,
    }


def arr(items: dict) -> dict:
    return {"type": "array", "items": items}


STR = {"type": "string"}
INT = {"type": "integer"}
BOOL = {"type": "boolean"}


def enum(*values: str) -> dict:
    return {"type": "string", "enum": list(values)}
