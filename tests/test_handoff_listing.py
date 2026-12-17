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
    assert all("goal" not in item for item in records)
    assert all("model" in item for item in records)
    assert all(set(item) == {
        "handoff_id", "validation_status", "created_at", "model", "status"
    } for item in records)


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


def test_list_recent_stops_after_scan_limit_without_loading_files(tmp_path, monkeypatch):
    store = HandoffStore(tmp_path / "nclaw")
    store.directory.mkdir(parents=True)
    for index in range(store.MAX_HANDOFF_SCAN + 1):
        (store.directory / f"handoff-{index:032x}.json").touch()

    def unexpected_load(_handoff_id):
        raise AssertionError("No handoff file may be opened after the scan limit")

    monkeypatch.setattr(store, "load", unexpected_load)
    with pytest.raises(ValueError, match="too many entries"):
        store.list_recent()


def test_store_rejects_symlinked_data_root(tmp_path):
    real_root = tmp_path / "real-nclaw"
    real_root.mkdir()
    linked_root = tmp_path / "linked-nclaw"
    linked_root.symlink_to(real_root, target_is_directory=True)

    with pytest.raises(ValueError, match="local data root"):
        HandoffStore(linked_root)


def test_store_accepts_regular_data_root(tmp_path):
    root = tmp_path / "nclaw"
    store = HandoffStore(root)
    assert store.root == root.resolve()
