"""Tests for local handoff storage and typed handoff files."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from shared.config import Settings
from shared.handoff import brief_key, read_json, read_model, write_json, write_model
from shared.schemas import Brief
from shared.storage import LocalStorage, S3Storage, build_storage

BRIEF = {
    "brief_id": str(uuid4()),
    "channel_id": str(uuid4()),
    "format": "short",
    "topic": "A test topic",
    "angle": "A test angle",
    "hook": "A test hook",
    "key_facts": [
        {
            "claim": "A claim",
            "sources": ["https://example.org/a", "https://example.net/b"],
            "confidence": "confirmed",
        }
    ],
    "tone": "calm",
    "target_length": 40,
    "trend_score": 50,
    "deadline": "2026-02-01T00:00:00Z",
}


@pytest.fixture()
def storage(tmp_path: Path) -> LocalStorage:
    return LocalStorage(tmp_path / "handoff")


def test_local_storage_round_trip(storage: LocalStorage) -> None:
    storage.write_bytes("a/b.json", b"{}")
    assert storage.exists("a/b.json")
    assert storage.read_bytes("a/b.json") == b"{}"
    assert storage.list("a/") == ["a/b.json"]
    assert storage.local_path("a/b.json") is not None
    storage.delete("a/b.json")
    assert not storage.exists("a/b.json")


def test_local_storage_rejects_traversal(storage: LocalStorage) -> None:
    with pytest.raises(ValueError):
        storage.write_bytes("../escape.txt", b"nope")
    with pytest.raises(ValueError):
        storage.read_bytes("/absolute.txt")


def test_typed_handoff_round_trip(storage: LocalStorage) -> None:
    brief = Brief.model_validate(BRIEF)
    key = brief_key(brief.brief_id)
    write_model(storage, key, brief)
    assert read_model(storage, key, Brief) == brief


def test_invalid_handoff_rejected_on_read(storage: LocalStorage) -> None:
    write_json(storage, "briefs/bad.json", {"brief_id": "not-a-uuid"})
    with pytest.raises(ValidationError):
        read_model(storage, "briefs/bad.json", Brief)
    assert read_json(storage, "briefs/bad.json")["brief_id"] == "not-a-uuid"


def test_build_storage_selects_backend(tmp_path: Path) -> None:
    local = build_storage(Settings(storage_backend="local", handoff_dir=str(tmp_path)))
    assert isinstance(local, LocalStorage)
    s3 = build_storage(Settings(storage_backend="s3", s3_bucket="bucket"))
    assert isinstance(s3, S3Storage)
