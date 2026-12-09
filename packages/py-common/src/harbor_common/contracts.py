"""Validation of events against the JSON Schemas in packages/contracts."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012


class ContractViolation(ValueError):
    """The event does not match its published contract."""


def contracts_dir() -> Path:
    """Directory with the *.schema.json files.

    `CONTRACTS_DIR` overrides the default (needed when the code runs from a
    container image that does not contain the whole monorepo).
    """
    override = os.environ.get("CONTRACTS_DIR")
    if override:
        return Path(override)
    # .../packages/py-common/src/harbor_common/contracts.py -> .../packages/contracts/events
    return Path(__file__).resolve().parents[3] / "contracts" / "events"


@lru_cache(maxsize=1)
def _validators() -> dict[str, Draft202012Validator]:
    schemas: dict[str, dict[str, Any]] = {}
    for path in sorted(contracts_dir().glob("*.schema.json")):
        schemas[path.name.removesuffix(".schema.json")] = json.loads(path.read_text("utf-8"))
    if not schemas:
        raise FileNotFoundError(f"no *.schema.json files found in {contracts_dir()}")

    registry: Registry[Any] = Registry()
    for schema in schemas.values():
        registry = registry.with_resource(
            schema["$id"], Resource.from_contents(schema, default_specification=DRAFT202012)
        )
    return {
        name: Draft202012Validator(schema, registry=registry)
        for name, schema in schemas.items()
        if name != "envelope"
    }


def validate_event(event: Mapping[str, Any]) -> None:
    """Validate a wire-format event (`Envelope.to_dict()`); raise ContractViolation if invalid."""
    event_type = event.get("event_type")
    version = event.get("schema_version")
    key = f"{event_type}.v{version}"
    validator = _validators().get(key)
    if validator is None:
        raise ContractViolation(f"no contract registered for {key!r}")
    error = next(iter(validator.iter_errors(event)), None)
    if error is not None:
        location = "/".join(str(p) for p in error.absolute_path) or "<root>"
        raise ContractViolation(f"{key}: {error.message} (at {location})")
