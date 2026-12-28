"""Tests for local sandbox intake and safe archive inspection."""
import hashlib
import os
import zipfile
from pathlib import Path

import pytest

from agents.sandmann import SandmannAgent
from sandbox.storage import LocalSandbox


def test_storage_layout_is_created_with_private_folders(tmp_path):
    storage = LocalSandbox(tmp_path / "device-data")
    assert all((storage.root / folder).is_dir() for folder in storage.FOLDERS)


def test_import_text_file_and_inspect(tmp_path):
    source = tmp_path / "hello.txt"
    source.write_text("Hallo NClaw", encoding="utf-8")
    agent = SandmannAgent(LocalSandbox(tmp_path / "data"))
    imported = agent.import_file(source)
    assert imported["status"] == "incoming"
    assert imported["size"] == len(b"Hallo NClaw")
    assert imported["sha256"] == hashlib.sha256(b"Hallo NClaw").hexdigest()
    result = agent.inspect(imported["path"])
    assert result["text"] == "Hallo NClaw"


def test_import_rejects_symlink_source(tmp_path):
    source = tmp_path / "real.txt"
    source.write_text("not a link", encoding="utf-8")
    alias = tmp_path / "alias.txt"
    alias.symlink_to(source)
    storage = LocalSandbox(tmp_path / "data")

    with pytest.raises(ValueError, match="non-symlink"):
        storage.import_file(alias)

    assert list(storage.folder("incoming").iterdir()) == []


def test_import_rejects_source_growth_and_removes_partial_copy(tmp_path, monkeypatch):
    source = tmp_path / "growing.txt"
    size_limit = 1024 * 1024
    source.write_bytes(b"x" * size_limit)
    storage = LocalSandbox(tmp_path / "data")
    monkeypatch.setattr("sandbox.storage.MAX_IMPORT_BYTES", size_limit)
    real_fdopen = os.fdopen

    class GrowingReader:
        def __init__(self, stream):
            self.stream = stream
            self.grown = False

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            self.stream.close()

        def read(self, size=-1):
            chunk = self.stream.read(size)
            if not self.grown:
                with source.open("ab") as changed:
                    changed.write(b"y")
                self.grown = True
            return chunk

    def fdopen_with_growth(fd, mode):
        return GrowingReader(real_fdopen(fd, mode))

    monkeypatch.setattr("sandbox.storage.os.fdopen", fdopen_with_growth)

    with pytest.raises(ValueError, match="import size limit"):
        storage.import_file(source)

    assert list(storage.folder("incoming").iterdir()) == []


def test_unknown_file_goes_to_quarantine(tmp_path):
    source = tmp_path / "payload.exe"
    source.write_bytes(b"not executed")
    agent = SandmannAgent(LocalSandbox(tmp_path / "data"))
    imported = agent.import_file(source)
    assert imported["status"] == "quarantine"
    result = agent.inspect(imported["path"])
    assert "notice" in result


def test_zip_inspection_lists_members_without_extracting(tmp_path):
    source = tmp_path / "sample.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("docs/readme.txt", "Hello")
    agent = SandmannAgent(LocalSandbox(tmp_path / "data"))
    imported = agent.import_file(source)
    result = agent.inspect(imported["path"])
    assert result["archive"]["files"] == ["docs/readme.txt"]
    assert not (tmp_path / "data" / "processing" / "docs").exists()


def test_zip_path_traversal_is_rejected(tmp_path):
    source = tmp_path / "bad.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("../escape.txt", "no")
    agent = SandmannAgent(LocalSandbox(tmp_path / "data"))
    imported = agent.import_file(source)
    with pytest.raises(ValueError):
        agent.inspect(imported["path"])


def test_move_only_accepts_files_inside_sandbox(tmp_path):
    storage = LocalSandbox(tmp_path / "data")
    source = tmp_path / "note.md"
    source.write_text("ok", encoding="utf-8")
    imported = storage.import_file(source)
    moved = storage.move_to(imported["path"], "approved")
    assert moved.parent == storage.folder("approved")


def test_move_rejects_symlinked_destination_folder(tmp_path):
    storage = LocalSandbox(tmp_path / "data")
    source = tmp_path / "note.txt"
    source.write_text("keep", encoding="utf-8")
    imported = storage.import_file(source)
    approved = storage.root / "approved"
    approved.rmdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    approved.symlink_to(outside, target_is_directory=True)

    with pytest.raises(ValueError, match="Unsafe sandbox folder"):
        storage.move_to(imported["path"], "approved")

    assert Path(imported["path"]).read_text(encoding="utf-8") == "keep"
    assert list(outside.iterdir()) == []


def test_move_does_not_overwrite_existing_destination(tmp_path):
    storage = LocalSandbox(tmp_path / "data")
    source = tmp_path / "note.txt"
    source.write_text("source", encoding="utf-8")
    imported = storage.import_file(source)
    target = storage.folder("approved") / Path(imported["path"]).name
    target.write_text("existing", encoding="utf-8")

    with pytest.raises(FileExistsError):
        storage.move_to(imported["path"], "approved")

    assert Path(imported["path"]).read_text(encoding="utf-8") == "source"
    assert target.read_text(encoding="utf-8") == "existing"


def test_folder_rejects_symlink(tmp_path):
    storage = LocalSandbox(tmp_path / "data")
    folder = storage.root / "incoming"
    folder.rmdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    folder.symlink_to(outside, target_is_directory=True)

    with pytest.raises(ValueError, match="Unsafe sandbox folder"):
        storage.folder("incoming")


def test_zip_duplicate_normalized_paths_are_rejected(tmp_path):
    source = tmp_path / "duplicate.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("docs/readme.txt", "first")
        archive.writestr("docs//readme.txt", "second")
    agent = SandmannAgent(LocalSandbox(tmp_path / "data"))
    imported = agent.import_file(source)

    with pytest.raises(ValueError, match="Doppelter ZIP-Pfad"):
        agent.inspect(imported["path"])


@pytest.mark.parametrize(
    "member_name",
    [
        "./docs/readme.txt",
        "docs/./readme.txt",
        "docs///readme.txt",
        "C:/docs/readme.txt",
        "C:docs/readme.txt",
        r"docs\\..\\escape.txt",
    ],
)
def test_zip_rejects_noncanonical_or_drive_relative_paths(tmp_path, member_name):
    source = tmp_path / "noncanonical.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr(member_name, "untrusted")
    agent = SandmannAgent(LocalSandbox(tmp_path / "data"))
    imported = agent.import_file(source)

    with pytest.raises(ValueError, match="Unsicherer ZIP-Pfad"):
        agent.inspect(imported["path"])


def test_zip_accepts_explicit_directory_entries(tmp_path):
    source = tmp_path / "directory.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("docs/", "")
        archive.writestr("docs/readme.txt", "Hello")
    agent = SandmannAgent(LocalSandbox(tmp_path / "data"))
    imported = agent.import_file(source)

    assert agent.inspect(imported["path"])["archive"]["files"] == ["docs/readme.txt"]
