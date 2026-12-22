"""Typed handoff files between agents.

Directory layout under the storage root::

    briefs/<brief_id>.json
    ready_test/<job_id>/{video.mp4,thumbnail.jpg,script.json,manifest.json}
    rejected/<job_id>/{manifest.json,test_report.json,fix_instructions.txt}
    ready/<job_id>/manifest.json
    published/<job_id>/{manifest.json,publish_log.json,screenshots/...}
    failed/<job_id>/error.json

Payloads are validated with the Pydantic contracts in ``shared.schemas`` on
both write and read.
"""

from __future__ import annotations

import json
from typing import Any, TypeVar
from uuid import UUID

from pydantic import BaseModel

from shared.storage import HandoffStorage

BRIEFS = "briefs"
READY_TEST = "ready_test"
REJECTED = "rejected"
READY = "ready"
PUBLISHED = "published"
FAILED = "failed"

STAGES = (READY_TEST, REJECTED, READY, PUBLISHED, FAILED)

ModelT = TypeVar("ModelT", bound=BaseModel)


def brief_key(brief_id: UUID | str) -> str:
    return f"{BRIEFS}/{brief_id}.json"


def job_key(stage: str, job_id: UUID | str, filename: str) -> str:
    if stage not in STAGES:
        raise ValueError(f"Unknown handoff stage: {stage!r}")
    return f"{stage}/{job_id}/{filename}"


def write_model(storage: HandoffStorage, key: str, model: BaseModel) -> str:
    """Validate + serialize a contract model into storage."""
    storage.write_bytes(key, model.model_dump_json(indent=2).encode("utf-8"))
    return key


def read_model(storage: HandoffStorage, key: str, model_cls: type[ModelT]) -> ModelT:
    """Read and validate a contract model from storage."""
    return model_cls.model_validate_json(storage.read_bytes(key))


def write_json(storage: HandoffStorage, key: str, payload: dict[str, Any]) -> str:
    storage.write_bytes(key, json.dumps(payload, indent=2, sort_keys=True).encode("utf-8"))
    return key


def read_json(storage: HandoffStorage, key: str) -> dict[str, Any]:
    return json.loads(storage.read_bytes(key).decode("utf-8"))
