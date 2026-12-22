"""Work-directory helpers: typed artifact files and the stage log."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

from app.pipeline.errors import MissingArtifactError
from app.pipeline.models import Stage

ModelT = TypeVar("ModelT", bound=BaseModel)

STAGE_LOG = "stage_log.json"


def write_model_file(path: Path, model: BaseModel) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(model.model_dump_json(indent=2), encoding="utf-8")
    return path


def read_model_file(path: Path, model_cls: type[ModelT], stage: Stage) -> ModelT:
    if not path.is_file():
        raise MissingArtifactError(stage, f"missing upstream artifact {path.name}")
    return model_cls.model_validate_json(path.read_text(encoding="utf-8"))


def write_json_file(path: Path, payload: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return path


def read_json_file(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def append_stage_log(work_dir: Path, stage: Stage, reason: str) -> dict[str, Any]:
    """Append one entry to ``stage_log.json`` (readable by tests and ops)."""
    log_path = work_dir / STAGE_LOG
    entries = read_json_file(log_path, default=[]) or []
    entry = {
        "stage": stage.value,
        "reason": reason,
        "at": datetime.now(timezone.utc).isoformat(),
    }
    entries.append(entry)
    write_json_file(log_path, entries)
    return entry


def read_stage_log(work_dir: Path) -> list[dict[str, Any]]:
    return list(read_json_file(work_dir / STAGE_LOG, default=[]) or [])
