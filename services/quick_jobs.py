"""Steed's quick jobs: the questions small enough for a small model.

A quick job asks one question and wants a JSON answer of a known shape (a
small JSON schema). A model on this computer is asked for that shape
(services.local_models), and an answer that doesn't fit makes way for your
sidebar agent (AgentOnce).
"""

import json
import re

THINKING = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)
MOST_CHARS = 20000


def json_answer(text):
    """The JSON value an answer holds: all of it, or the first object or list
    in it (after a model's <think> notes or a code fence); ValueError."""
    text = THINKING.sub("", text if isinstance(text, str) else "")[:MOST_CHARS]
    fenced = FENCE.match(text)
    text = (fenced.group(1) if fenced else text).strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    decoder = json.JSONDecoder()
    for start, character in enumerate(text):
        if character in "{[":
            try:
                return decoder.raw_decode(text[start:])[0]
            except ValueError:
                continue
    raise ValueError("The answer holds no JSON.")


TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "integer": int,
    "number": (int, float),
}


def conforms(value, schema):
    """Whether value has the shape a (small) JSON schema describes: type,
    properties, required, items, maxItems and enum."""
    kind = schema.get("type")
    if kind is not None:
        if kind in ("integer", "number") and isinstance(value, bool):
            return False
        if not isinstance(value, TYPES[kind]):
            return False
    if "enum" in schema and value not in schema["enum"]:
        return False
    if isinstance(value, dict):
        if any(name not in value for name in schema.get("required", ())):
            return False
        for name, part in schema.get("properties", {}).items():
            if name in value and not conforms(value[name], part):
                return False
    if isinstance(value, list):
        if len(value) > schema.get("maxItems", len(value)):
            return False
        items = schema.get("items")
        if items is not None and not all(conforms(item, items) for item in value):
            return False
    return True


def shaped(value, schema):
    """A bare list where the schema wants {"<its one list>": [...]}, as
    small models sometimes answer: wrapped; anything else as it is."""
    required = schema.get("required", ())
    if (
        isinstance(value, list)
        and schema.get("type") == "object"
        and len(required) == 1
        and schema.get("properties", {}).get(required[0], {}).get("type") == "array"
    ):
        return {required[0]: value}
    return value


def fits(text, schema):
    """Whether an answer is JSON of the job's shape."""
    try:
        return conforms(shaped(json_answer(text), schema), schema)
    except ValueError:
        return False
