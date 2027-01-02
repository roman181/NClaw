"""Tests for bounded, read-only handoff summaries."""
import json
import os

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


def test_list_recent_sorts_timestamps_by_absolute_time(tmp_path):
    store = HandoffStore(tmp_path / "nclaw")
    earlier = _create(store, "earlier")
    later = _create(store, "later")

    earlier_path = store.directory / f"handoff-{earlier}.json"
    later_path = store.directory / f"handoff-{later}.json"
    earlier_payload = json.loads(earlier_path.read_text(encoding="utf-8"))
    later_payload = json.loads(later_path.read_text(encoding="utf-8"))

    # 10:00 at UTC+02:00 is 08:00 UTC; 08:30 UTC is later.
    earlier_payload["created_at"] = "2026-12-18T10:00:00+02:00"
    later_payload["created_at"] = "2026-12-18T08:30:00+00:00"
    earlier_path.write_text(json.dumps(earlier_payload), encoding="utf-8")
    later_path.write_text(json.dumps(later_payload), encoding="utf-8")

    records = store.list_recent()
    assert [item["handoff_id"] for item in records] == [later, earlier]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO files require POSIX")
def test_load_rejects_fifo_without_blocking(tmp_path):
    store = HandoffStore(tmp_path / "nclaw")
    handoff_id = _create(store)
    path = store.directory / f"handoff-{handoff_id}.json"
    path.unlink()
    os.mkfifo(path)

    with pytest.raises(ValueError, match="file type or size"):
        store.load(handoff_id)


def test_load_rejects_excessively_nested_json(tmp_path):
    store = HandoffStore(tmp_path / "nclaw")
    handoff_id = _create(store)
    path = store.directory / f"handoff-{handoff_id}.json"
    # 10,000 levels exceed CPython's JSON decoder recursion limit while
    # remaining well below the 64-KiB handoff size limit.
    depth = 10_000
    path.write_text("[" * depth + "]" * depth, encoding="utf-8")

    with pytest.raises(ValueError, match="Malformed handoff JSON"):
        store.load(handoff_id)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("goal", None),
        ("goal", 7),
        ("model", None),
        ("model", []),
        ("estimated_tokens", True),
        ("estimated_tokens", 1.5),
        ("context_window", False),
        ("context_window", 1000.5),
        ("usage_ratio", True),
        ("usage_ratio", float("nan")),
        ("usage_ratio", float("inf")),
        ("usage_ratio", 10**1000),
        ("usage_ratio", "0.5"),
    ],
)
def test_create_rejects_invalid_input_types_before_writing(tmp_path, field, value):
    store = HandoffStore(tmp_path / "nclaw")
    arguments = {
        "goal": "inspect",
        "model": "llama3.2",
        "estimated_tokens": 10,
        "context_window": 1000,
        "usage_ratio": 0.01,
    }
    arguments[field] = value

    with pytest.raises(ValueError):
        store.create(**arguments)

    assert not store.directory.exists()


@pytest.mark.parametrize(
    ("goal", "model", "message"),
    [
        ("x" * 16_385, "llama3.2", "goal must contain"),
        ("inspect", "m" * 16_385, "model must contain"),
        (chr(10) * 16_384, chr(10) * 16_384, "64-KiB size limit"),
        (chr(0xD800), "llama3.2", "valid UTF-8"),
    ],
)
def test_create_rejects_payloads_that_cannot_be_loaded(tmp_path, goal, model, message):
    store = HandoffStore(tmp_path / "nclaw")

    with pytest.raises(ValueError, match=message):
        store.create(
            goal=goal,
            model=model,
            estimated_tokens=10,
            context_window=1000,
            usage_ratio=0.01,
        )

    assert not store.directory.exists()
