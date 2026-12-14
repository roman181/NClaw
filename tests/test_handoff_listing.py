"""Tests for bounded, read-only handoff summaries."""
import json

import pytest

from tokenguard.handoff import HandoffStore


def _create(store: HandoffStore, goal: str = "inspect") -> str:
    path = store.create(
        goal=goal,
        model="llama3.2",
        estimated_tokens=920,
        context_window=1000,
        usage_ratio=0.92,
    )
    return path.stem.removeprefix("handoff-")


def test_list_recent_returns_valid_summaries_only(tmp_path):
    store = HandoffStore(tmp_path / "nclaw")
    first = _create(store, "first")
    second = _create(store, "second")

    records = store.list_recent()
    ids = {item["handoff_id"] for item in records}
    assert ids == {first, second}
    assert all(item["validation_status"] == "valid" for item in records)
    assert all(item["status"] == "waiting_for_manual_resume" for item in records)


def test_list_recent_reports_invalid_file_without_exposing_content(tmp_path):
    store = HandoffStore(tmp_path / "nclaw")
    handoff_id = _create(store, "sensitive untrusted content")
    path = store.directory / f"handoff-{handoff_id}.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["schema_version"] = 999
    path.write_text(json.dumps(payload), encoding="utf-8")

    records = store.list_recent()
    assert records == [{
        "handoff_id": handoff_id,
        "validation_status": "invalid",
        "created_at": "",
    }]
    assert "goal" not in records[0]


def test_list_recent_ignores_unrecognized_names_and_symlinks(tmp_path):
    store = HandoffStore(tmp_path / "nclaw")
    handoff_id = _create(store)
    path = store.directory / f"handoff-{handoff_id}.json"
    outside = tmp_path / "outside.json"
    outside.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    path.unlink()
    path.symlink_to(outside)
    (store.directory / "notes.json").write_text("{}", encoding="utf-8")

    records = store.list_recent()
    assert len(records) == 1
    assert records[0]["handoff_id"] == handoff_id
    assert records[0]["validation_status"] == "invalid"


@pytest.mark.parametrize("limit", [0, 101, True, 1.5, "10"])
def test_list_recent_rejects_invalid_limit(tmp_path, limit):
    store = HandoffStore(tmp_path / "nclaw")
    with pytest.raises(ValueError, match="limit"):
        store.list_recent(limit)


def test_list_recent_returns_empty_when_directory_is_missing(tmp_path):
    store = HandoffStore(tmp_path / "nclaw")
    assert store.list_recent() == []


def test_list_recent_rejects_oversized_directory_before_reading_files(
    tmp_path, monkeypatch
):
    store = HandoffStore(tmp_path / "nclaw")
    store.directory.mkdir(parents=True)
    names = [
        f"handoff-{index:032x}.json"
        for index in range(store.MAX_HANDOFF_SCAN + 1)
    ]
    monkeypatch.setattr("tokenguard.handoff.os.listdir", lambda _fd: names)

    with pytest.raises(ValueError, match="too many entries"):
        store.list_recent()
