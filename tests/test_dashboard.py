"""Integration tests for the loopback dashboard API."""
from __future__ import annotations

import json
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

import dashboard.server as dashboard_server
from tasks.store import TaskStore


def test_dashboard_serves_ui_and_local_task_api(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(dashboard_server, "STORE", TaskStore(tmp_path / "tasks.sqlite3"))
    server = ThreadingHTTPServer(("127.0.0.1", 0), dashboard_server.DashboardHandler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(base + "/", timeout=3) as response:
            assert response.status == 200
            assert response.headers["X-Frame-Options"] == "DENY"
            assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
            assert b"NClaw" in response.read()

        payload = json.dumps({"title": "Dashboard testen", "priority": 2}).encode()
        request = Request(base + "/api/tasks", data=payload, headers={"Content-Type": "application/json", "Origin": base}, method="POST")
        with urlopen(request, timeout=3) as response:
            created = json.loads(response.read())
            assert response.status == 201
            assert created["task"]["title"] == "Dashboard testen"

        with urlopen(base + "/manifest.webmanifest", timeout=3) as response:
            manifest = json.loads(response.read())
            assert response.status == 200
            assert response.headers["Content-Type"].startswith("application/manifest+json")
            assert manifest["display"] == "standalone"
            assert manifest["start_url"] == "/"

        with urlopen(base + "/sw.js", timeout=3) as response:
            service_worker = response.read().decode("utf-8")
            assert response.status == 200
            assert "addAll" in service_worker
            assert "/api/" in service_worker
            assert "APP_SHELL.includes(url.pathname)" in service_worker
            assert "Never cache API responses or arbitrary same-origin URLs" in service_worker

        with urlopen(base + "/icon.svg", timeout=3) as response:
            assert response.status == 200
            assert response.headers["Content-Type"].startswith("image/svg+xml")

        with urlopen(base + "/api/status", timeout=3) as response:
            status = json.loads(response.read())
            assert status["counts"]["queued"] == 1

        with urlopen(base + "/app.js", timeout=3) as response:
            app_script = response.read().decode("utf-8")
            assert "async function renderActivity()" in app_script
            assert '"/api/tasks/"+encodeURIComponent(task.id)+"/history"' in app_script
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_dashboard_does_not_expose_arbitrary_command_route(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(dashboard_server, "STORE", TaskStore(tmp_path / "tasks.sqlite3"))
    server = ThreadingHTTPServer(("127.0.0.1", 0), dashboard_server.DashboardHandler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/execute",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urlopen(request, timeout=3)
            raise AssertionError("Arbitrary command route must not exist")
        except HTTPError as error:
            assert error.code == 404
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_task_history_endpoint_returns_auditable_status_events(tmp_path: Path, monkeypatch):
    store = TaskStore(tmp_path / "tasks.sqlite3")
    task = store.create("Historie prüfen", priority=2)
    store.transition(task["id"], "in_progress", "Arbeit begonnen")
    monkeypatch.setattr(dashboard_server, "STORE", store)
    server = ThreadingHTTPServer(("127.0.0.1", 0), dashboard_server.DashboardHandler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        url = "http://127.0.0.1:{}/api/tasks/{}/history".format(server.server_port, task["id"])
        with urlopen(url, timeout=3) as response:
            payload = json.loads(response.read())
            assert response.status == 200
            assert [event["new_status"] for event in payload["events"]] == ["queued", "in_progress"]
            assert payload["events"][1]["note"] == "Arbeit begonnen"
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_task_history_endpoint_returns_404_for_unknown_task(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(dashboard_server, "STORE", TaskStore(tmp_path / "tasks.sqlite3"))
    server = ThreadingHTTPServer(("127.0.0.1", 0), dashboard_server.DashboardHandler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        try:
            urlopen(f"http://127.0.0.1:{server.server_port}/api/tasks/missing/history", timeout=3)
            raise AssertionError("Unknown task history must return 404")
        except HTTPError as error:
            assert error.code == 404
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)

def test_system_metrics_shape():
    metrics = dashboard_server.system_metrics()
    assert metrics["ok"] is True
    assert isinstance(metrics["platform"], str)
    assert 0 <= metrics["disk"]["used_percent"] <= 100
    assert metrics["memory"] is None or 0 <= metrics["memory"]["used_percent"] <= 100



def test_agent_status_endpoint_reports_local_service_state(monkeypatch):
    monkeypatch.setattr(
        dashboard_server,
        "ollama_status",
        lambda: {
            "ok": True,
            "available": False,
            "version": None,
            "endpoint": "127.0.0.1:11434",
        },
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), dashboard_server.DashboardHandler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with urlopen(f"http://127.0.0.1:{server.server_port}/api/agent-status", timeout=3) as response:
            status = json.loads(response.read())
            assert response.status == 200
            assert status["ok"] is True
            assert status["available"] is False
            assert status["endpoint"] == "127.0.0.1:11434"
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)



def test_ollama_status_uses_explicit_private_lan_host(monkeypatch):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def read(self, size):
            assert size == 4096
            return b'{"version": "0.6.2"}'

    class Opener:
        def open(self, request, timeout):
            assert request.full_url == "http://192.168.1.50:11434/api/version"
            assert timeout == 0.8
            return Response()

    monkeypatch.setenv("OLLAMA_HOST", "http://192.168.1.50:11434")
    monkeypatch.setattr(dashboard_server, "build_opener", lambda *handlers: Opener())
    status = dashboard_server.ollama_status()
    assert status == {
        "ok": True,
        "available": True,
        "version": "0.6.2",
        "endpoint": "192.168.1.50:11434",
    }


def test_ollama_status_rejects_public_hosts(monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", "https://example.com:11434")
    status = dashboard_server.ollama_status()
    assert status["ok"] is True
    assert status["available"] is False
    assert status["version"] is None
    assert status["endpoint"] == "Ungültige OLLAMA_HOST-Konfiguration"

def test_ollama_status_does_not_follow_redirects(monkeypatch):
    calls = []
    handlers = []

    class Opener:
        def open(self, request, timeout):
            calls.append((request.full_url, timeout))
            raise HTTPError(
                request.full_url,
                302,
                "Found",
                {"Location": "https://example.com/api/version"},
                None,
            )

    def fake_build_opener(*configured_handlers):
        handlers.extend(configured_handlers)
        return Opener()

    monkeypatch.setenv("OLLAMA_HOST", "http://192.168.1.50:11434")
    monkeypatch.setattr(dashboard_server, "build_opener", fake_build_opener)

    status = dashboard_server.ollama_status()

    assert status["ok"] is True
    assert status["available"] is False
    assert status["version"] is None
    assert status["endpoint"] == "192.168.1.50:11434"
    assert calls == [("http://192.168.1.50:11434/api/version", 0.8)]
    assert len(handlers) == 1
    assert isinstance(handlers[0], dashboard_server._NoRedirect)
    assert handlers[0].redirect_request(None, None, 302, "Found", {}, "https://example.com/api/version") is None




def test_local_backup_command_creates_verified_backup(tmp_path: Path, monkeypatch):
    store = TaskStore(tmp_path / "private" / "tasks.sqlite3")
    task = store.create("Backup from command center")
    monkeypatch.setattr(dashboard_server, "STORE", store)
    server = ThreadingHTTPServer(("127.0.0.1", 0), dashboard_server.DashboardHandler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/backup",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=3) as response:
            result = json.loads(response.read())
            assert response.status == 201
            assert result["ok"] is True
            assert result["filename"].startswith("tasks-")
            backup = store.path.parent / "backups" / result["filename"]
            copied = TaskStore(backup)
            assert copied.get(str(task["id"]))["title"] == "Backup from command center"
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_backup_history_lists_only_recent_backup_files(tmp_path: Path, monkeypatch):
    store = TaskStore(tmp_path / "private" / "tasks.sqlite3")
    backup_dir = store.path.parent / "backups"
    backup_dir.mkdir()
    valid_backup = store.backup(backup_dir / "tasks-20261113T100000000000Z.sqlite3")
    (backup_dir / "notes.txt").write_text("not a backup", encoding="utf-8")
    (backup_dir / "tasks-invalid.sqlite3-link").write_text("not a sqlite backup", encoding="utf-8")
    (backup_dir / "tasks-symlink.sqlite3").symlink_to(valid_backup)

    monkeypatch.setattr(dashboard_server, "STORE", store)
    server = ThreadingHTTPServer(("127.0.0.1", 0), dashboard_server.DashboardHandler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with urlopen(f"http://127.0.0.1:{server.server_port}/api/backups", timeout=3) as response:
            payload = json.loads(response.read())
            assert response.status == 200
            assert [item["filename"] for item in payload["backups"]] == [valid_backup.name]
            assert payload["backups"][0]["size"] > 0
            assert payload["backups"][0]["modified_at"]
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_command_center_exposes_only_read_only_diagnostics_controls(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(dashboard_server, "STORE", TaskStore(tmp_path / "tasks.sqlite3"))
    server = ThreadingHTTPServer(("127.0.0.1", 0), dashboard_server.DashboardHandler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with urlopen(f"http://127.0.0.1:{server.server_port}/", timeout=3) as response:
            page = response.read().decode("utf-8")
            assert 'id="diag-platform"' in page
            assert 'id="diag-agent"' in page
            assert 'data-command="diagnostics-refresh"' in page
            assert "keine Befehlsausführung" in page
        with urlopen(f"http://127.0.0.1:{server.server_port}/app.js", timeout=3) as response:
            script = response.read().decode("utf-8")
            assert "async function refreshDiagnostics()" in script
            assert 'api("/api/system")' in script
            assert 'api("/api/agent-status")' in script
            assert 'data-command="execute"' not in script
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_agent_models_endpoint_lists_metadata_without_loading_models(monkeypatch):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def read(self, size):
            assert size == 32_768
            return json.dumps({"models": [
                {"name": "llama3:latest", "size": 1024, "modified_at": "2026-11-13T10:00:00Z"},
                {"name": "qwen2:latest", "size": 2048},
                {"digest": "ignored"},
            ]}).encode()

    class Opener:
        def open(self, request, timeout):
            assert request.full_url == "http://127.0.0.1:11434/api/tags"
            assert request.get_method() == "GET"
            assert timeout == 1.0
            return Response()

    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:11434")
    monkeypatch.setattr(dashboard_server, "ollama_status", lambda: {
        "ok": True, "available": True, "endpoint": "127.0.0.1:11434",
    })
    monkeypatch.setattr(dashboard_server, "build_opener", lambda *handlers: Opener())
    result = dashboard_server.ollama_models()
    assert result["available"] is True
    assert [model["name"] for model in result["models"]] == ["llama3:latest", "qwen2:latest"]
    assert result["models"][0]["size"] == 1024


def test_agent_models_endpoint_returns_empty_when_ollama_unavailable(monkeypatch):
    monkeypatch.setattr(dashboard_server, "ollama_status", lambda: {
        "ok": True, "available": False, "endpoint": "127.0.0.1:11434",
    })
    result = dashboard_server.ollama_models()
    assert result["available"] is False
    assert result["models"] == []


def test_backup_history_returns_json_serializable_timestamp(tmp_path: Path, monkeypatch):
    store = TaskStore(tmp_path / "private" / "tasks.sqlite3")
    backup_dir = store.path.parent / "backups"
    backup_dir.mkdir()
    store.backup(backup_dir / "tasks-json.sqlite3")
    monkeypatch.setattr(dashboard_server, "STORE", store)
    server = ThreadingHTTPServer(("127.0.0.1", 0), dashboard_server.DashboardHandler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with urlopen(f"http://127.0.0.1:{server.server_port}/api/backups", timeout=3) as response:
            payload = json.loads(response.read())
            assert response.status == 200
            assert payload["backups"][0]["modified_at"].endswith("+00:00")
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_agent_models_api_route_returns_read_only_inventory(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(dashboard_server, "STORE", TaskStore(tmp_path / "tasks.sqlite3"))
    monkeypatch.setattr(dashboard_server, "ollama_models", lambda: {
        "ok": True,
        "available": True,
        "endpoint": "127.0.0.1:11434",
        "models": [{"name": "llama3:latest", "size": 1024, "modified_at": None}],
    })
    server = ThreadingHTTPServer(("127.0.0.1", 0), dashboard_server.DashboardHandler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with urlopen(f"http://127.0.0.1:{server.server_port}/api/agent-models", timeout=3) as response:
            payload = json.loads(response.read())
            assert response.status == 200
            assert payload["models"][0]["name"] == "llama3:latest"
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)

def test_dashboard_rejects_untrusted_host_headers(tmp_path: Path, monkeypatch):
    store = TaskStore(tmp_path / "tasks.sqlite3")
    monkeypatch.setattr(dashboard_server, "STORE", store)
    server = ThreadingHTTPServer(("127.0.0.1", 0), dashboard_server.DashboardHandler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        request = Request(base + "/api/status", headers={"Host": "attacker.example"})
        try:
            urlopen(request, timeout=3)
            raise AssertionError("Untrusted Host header must be rejected")
        except HTTPError as error:
            assert error.code == 421

        request = Request(
            base + "/api/tasks",
            data=json.dumps({"title": "Must not be created"}).encode(),
            headers={"Host": "attacker.example", "Content-Type": "text/plain"},
            method="POST",
        )
        try:
            urlopen(request, timeout=3)
            raise AssertionError("DNS-rebinding Host header must be rejected")
        except HTTPError as error:
            assert error.code == 421
        assert store.list() == []
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_dashboard_rejects_cross_origin_simple_post(tmp_path: Path, monkeypatch):
    store = TaskStore(tmp_path / "tasks.sqlite3")
    monkeypatch.setattr(dashboard_server, "STORE", store)
    server = ThreadingHTTPServer(("127.0.0.1", 0), dashboard_server.DashboardHandler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        request = Request(
            base + "/api/tasks",
            data=json.dumps({"title": "Cross-site request"}).encode(),
            headers={"Content-Type": "text/plain", "Origin": "http://attacker.example"},
            method="POST",
        )
        try:
            urlopen(request, timeout=3)
            raise AssertionError("Cross-origin POST must be rejected")
        except HTTPError as error:
            assert error.code == 403
        assert store.list() == []

        request = Request(
            base + "/api/tasks",
            data=json.dumps({"title": "Fetch metadata request"}).encode(),
            headers={"Content-Type": "text/plain", "Sec-Fetch-Site": "cross-site"},
            method="POST",
        )
        try:
            urlopen(request, timeout=3)
            raise AssertionError("Cross-site Fetch Metadata must be rejected")
        except HTTPError as error:
            assert error.code == 403
        assert store.list() == []
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)



def test_dashboard_handoff_endpoint_is_read_only_and_hides_task_content(tmp_path: Path, monkeypatch):
    from tokenguard.handoff import HandoffStore

    handoffs = HandoffStore(tmp_path / "nclaw")
    path = handoffs.create(
        goal="private task text must not be exposed",
        model="llama3.2",
        estimated_tokens=920,
        context_window=1000,
        usage_ratio=0.92,
    )
    monkeypatch.setattr(dashboard_server, "HANDOFFS", handoffs)
    server = ThreadingHTTPServer(("127.0.0.1", 0), dashboard_server.DashboardHandler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with urlopen(f"http://127.0.0.1:{server.server_port}/api/handoffs", timeout=3) as response:
            payload = json.loads(response.read())
            assert response.status == 200
            assert len(payload["handoffs"]) == 1
            item = payload["handoffs"][0]
            assert item["handoff_id"] == path.stem.removeprefix("handoff-")
            assert item["validation_status"] == "valid"
            assert item["model"] == "llama3.2"
            assert "goal" not in item
            assert "private task text" not in json.dumps(payload)
        assert handoffs.load(item["handoff_id"])["status"] == "waiting_for_manual_resume"
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_dashboard_handoff_endpoint_returns_unavailable_for_unsafe_store(monkeypatch):
    class UnsafeStore:
        def list_recent(self, limit=20):
            raise ValueError("unsafe path details must not leak")

    monkeypatch.setattr(dashboard_server, "HANDOFFS", UnsafeStore())
    server = ThreadingHTTPServer(("127.0.0.1", 0), dashboard_server.DashboardHandler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with pytest.raises(HTTPError) as error:
            urlopen(f"http://127.0.0.1:{server.server_port}/api/handoffs", timeout=3)
        assert error.value.code == 503
        body = json.loads(error.value.read())
        assert body == {"error": "Local handoff store is unavailable or unsafe"}
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
