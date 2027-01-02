"""Atomic, private JSON handoff files for local NClaw continuation."""
from __future__ import annotations

import json
import math
import os
import re
import stat
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, ClassVar


class HandoffStore:
    """Store version-1 handoffs locally; loading never resumes execution."""

    MAX_HANDOFF_BYTES = 64 * 1024
    MAX_HANDOFF_SCAN = 1000
    _FIELDS: ClassVar[frozenset[str]] = frozenset({
        "schema_version", "handoff_id", "created_at", "project", "model",
        "goal", "estimated_tokens", "context_window", "usage_ratio",
        "status", "notes",
    })

    def __init__(self, sandbox_root: str | Path) -> None:
        configured_root = Path(sandbox_root).expanduser()
        if configured_root.is_symlink():
            raise ValueError("Unsafe local data root: symbolic links are not allowed")
        self.root = configured_root.resolve()
        self.directory = self.root / "metadata" / "handoffs"

    def create(self, *, goal: str, model: str, estimated_tokens: int,
               context_window: int, usage_ratio: float) -> Path:
        if not isinstance(goal, str) or not goal.strip() or len(goal) > 16_384:
            raise ValueError("Handoff goal must contain 1 to 16384 characters")
        if not isinstance(model, str) or not model.strip() or len(model) > 16_384:
            raise ValueError("Handoff model must contain 1 to 16384 characters")
        if type(estimated_tokens) is not int or estimated_tokens < 0:
            raise ValueError("Invalid handoff estimated_tokens")
        if type(context_window) is not int or context_window < 1:
            raise ValueError("Invalid handoff context_window")
        if (
            isinstance(usage_ratio, bool)
            or not isinstance(usage_ratio, (int, float))
            or (type(usage_ratio) is float and not math.isfinite(usage_ratio))
            or not 0 <= usage_ratio <= 10
        ):
            raise ValueError("Invalid handoff usage_ratio")
        handoff_id = uuid.uuid4().hex
        payload = {
            "schema_version": 1,
            "handoff_id": handoff_id,
            "created_at": datetime.now(timezone.utc).isoformat(),  # noqa: UP017
            "project": "NClaw",
            "model": model,
            "goal": goal,
            "estimated_tokens": estimated_tokens,
            "context_window": context_window,
            "usage_ratio": round(usage_ratio, 4),
            "status": "waiting_for_manual_resume",
            "notes": [
                "Token count is an estimate, not Ollama's exact tokenizer output.",
                "No model switch or external upload was performed.",
            ],
        }
        try:
            serialized = (
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
            ).encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValueError("Handoff content must be valid UTF-8") from exc
        if len(serialized) > self.MAX_HANDOFF_BYTES:
            raise ValueError("Handoff content exceeds the 64-KiB size limit")

        metadata = self.root / "metadata"
        if metadata.is_symlink():
            raise ValueError("Unsafe metadata directory")
        metadata.mkdir(parents=True, exist_ok=True, mode=0o700)
        if self.directory.is_symlink():
            raise ValueError("Unsafe handoff directory")
        self.directory.mkdir(mode=0o700, exist_ok=True)
        if not self.directory.resolve().is_relative_to(self.root):
            raise ValueError("Handoff directory escaped local data root")
        target = self.directory / f"handoff-{handoff_id}.json"
        temporary = self.directory / f".{handoff_id}.tmp"
        try:
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(serialized)
            temporary.replace(target)
        finally:
            if temporary.exists():
                temporary.unlink()
        try:
            target.chmod(0o600)
        except OSError:
            pass
        return target

    @staticmethod
    def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate handoff JSON key")
            result[key] = value
        return result

    @classmethod
    def _validate(cls, payload: Any, expected_id: str) -> dict[str, Any]:
        if not isinstance(payload, dict) or set(payload) != cls._FIELDS:
            raise ValueError("Invalid handoff fields")
        if type(payload["schema_version"]) is not int or payload["schema_version"] != 1:
            raise ValueError("Unsupported handoff schema version")
        if payload["handoff_id"] != expected_id or payload["project"] != "NClaw":
            raise ValueError("Handoff identity mismatch")
        if payload["status"] != "waiting_for_manual_resume":
            raise ValueError("Invalid handoff status")
        for field in ("goal", "model"):
            value = payload[field]
            if not isinstance(value, str) or not value.strip() or len(value) > 16_384:
                raise ValueError(f"Invalid handoff {field}")
        for field, minimum in (("estimated_tokens", 0), ("context_window", 1)):
            value = payload[field]
            if type(value) is not int or value < minimum:
                raise ValueError(f"Invalid handoff {field}")
        ratio = payload["usage_ratio"]
        if (
            isinstance(ratio, bool)
            or not isinstance(ratio, (int, float))
            or not 0 <= ratio <= 10
        ):
            raise ValueError("Invalid handoff usage ratio")
        try:
            timestamp = datetime.fromisoformat(payload["created_at"])
            if timestamp.tzinfo is None or timestamp.utcoffset() is None:
                raise ValueError("Handoff timestamp must include a timezone")
        except (TypeError, ValueError):
            raise ValueError("Invalid handoff timestamp") from None
        notes = payload["notes"]
        if not isinstance(notes, list) or len(notes) > 32 or not all(
            isinstance(note, str) and len(note) <= 1024 for note in notes
        ):
            raise ValueError("Invalid handoff notes")
        return payload

    def load(self, handoff_id: str) -> dict[str, Any]:
        """Validate and return a handoff by UUID hex; never resumes execution."""
        try:
            normalized_id = uuid.UUID(hex=handoff_id).hex
        except (ValueError, TypeError, AttributeError):
            raise ValueError("Invalid handoff ID") from None
        if normalized_id != handoff_id:
            raise ValueError("Invalid handoff ID")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        directory_flags = flags | getattr(os, "O_DIRECTORY", 0)
        file_flags = flags | getattr(os, "O_NONBLOCK", 0)
        metadata_fd = handoffs_fd = descriptor = None
        try:
            metadata_fd = os.open(self.root / "metadata", directory_flags)
            handoffs_fd = os.open("handoffs", directory_flags, dir_fd=metadata_fd)
            descriptor = os.open(
                f"handoff-{normalized_id}.json", file_flags, dir_fd=handoffs_fd
            )
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or info.st_size > self.MAX_HANDOFF_BYTES:
                raise ValueError("Invalid handoff file type or size")
            with os.fdopen(descriptor, "rb") as stream:
                descriptor = None
                raw = stream.read(self.MAX_HANDOFF_BYTES + 1)
        except OSError as exc:
            raise ValueError("Handoff file is unavailable or unsafe") from exc
        finally:
            for fd in (descriptor, handoffs_fd, metadata_fd):
                if fd is not None:
                    os.close(fd)
        if len(raw) > self.MAX_HANDOFF_BYTES:
            raise ValueError("Handoff file exceeds size limit")
        try:
            payload = json.loads(
                raw.decode("utf-8"), object_pairs_hook=self._reject_duplicate_keys
            )
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
            raise ValueError("Malformed handoff JSON") from exc
        return self._validate(payload, normalized_id)

    def list_recent(self, limit: int = 20) -> list[dict[str, Any]]:
        """List bounded, privacy-minimized summaries; never resumes execution."""
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Handoff list limit must be an integer from 1 to 100")

        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        directory_flags = flags | getattr(os, "O_DIRECTORY", 0)
        metadata_fd = handoffs_fd = None
        try:
            metadata_fd = os.open(self.root / "metadata", directory_flags)
            handoffs_fd = os.open("handoffs", directory_flags, dir_fd=metadata_fd)
            names: list[str] = []
            with os.scandir(handoffs_fd) as entries:
                for entry in entries:
                    if len(names) >= self.MAX_HANDOFF_SCAN:
                        raise ValueError(
                            "Handoff directory contains too many entries to scan safely"
                        )
                    names.append(entry.name)
        except FileNotFoundError:
            return []
        except OSError as exc:
            raise ValueError("Handoff directory is unavailable or unsafe") from exc
        finally:
            for fd in (handoffs_fd, metadata_fd):
                if fd is not None:
                    os.close(fd)

        records: list[dict[str, Any]] = []
        for name in names:
            match = re.fullmatch(r"handoff-([0-9a-f]{32})\.json", name)
            if match is None:
                continue
            handoff_id = match.group(1)
            try:
                payload = self.load(handoff_id)
            except ValueError:
                records.append({
                    "handoff_id": handoff_id,
                    "validation_status": "invalid",
                    "created_at": "",
                })
                continue
            records.append({
                "handoff_id": handoff_id,
                "validation_status": "valid",
                "created_at": payload["created_at"],
                "model": payload["model"],
                "status": payload["status"],
            })

        def chronological_key(item: dict[str, Any]) -> tuple[datetime, str]:
            try:
                created_at = datetime.fromisoformat(item["created_at"]).astimezone(
                    timezone.utc  # noqa: UP017 - datetime.UTC is unavailable on Python 3.10
                )
            except (TypeError, ValueError):
                created_at = datetime.min.replace(tzinfo=timezone.utc)  # noqa: UP017 - keep Python 3.10 compatibility
            return created_at, item["handoff_id"]

        records.sort(key=chronological_key, reverse=True)
        return records[:limit]
