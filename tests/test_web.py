"""Tests for the WebUI backend (auto_epub.web) - FastAPI + 任务队列。

全部用假 translator 注入：不联网、不碰真实 ~/.auto-epub、不发任何模型请求。
作法与既有套件一致（缓存/日志走临时目录或 Mock），EPUB 用 conftest 的内存样本。
"""

import pytest

try:
    import asyncio
    import json
    import time
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import Mock

    from fastapi.testclient import TestClient

    from auto_epub.models import ProgressEvent
    from auto_epub.web.app import create_app
    from auto_epub.web.providers import ProviderStore
    from auto_epub.web.store import JobStore
except ImportError:
    # 没装 web extra 时整模块跳过，不许拖累纯 CLI 环境的默认套件收集
    pytest.skip("web extra 未安装（uv sync --extra web）", allow_module_level=True)


def _emit(callback, event_type, **payload):
    if callback is not None:
        callback(ProgressEvent(type=event_type, payload=payload))


class FakeTranslator:
    """按脚本发射事件并写出输出文件；blocked=True 时挂在那里等取消。"""

    def __init__(self, *, blocked=False, fail_second_chapter=False, log_file=None):
        self.blocked = blocked
        self.fail_second_chapter = fail_second_chapter
        self.logger = SimpleNamespace(log_file=str(log_file) if log_file else None)
        self.calls = []

    async def translate_epub(
        self,
        input_file,
        target_language,
        translate_images=False,
        translate_toc=True,
        resume=True,
        output_file=None,
        progress_callback=None,
    ):
        self.calls.append(
            {
                "input_file": input_file,
                "target_language": target_language,
                "translate_images": translate_images,
                "translate_toc": translate_toc,
                "resume": resume,
                "output_file": output_file,
            }
        )
        cb = progress_callback
        _emit(
            cb,
            "job_started",
            total_chapters=2,
            source_lang="en",
            target_lang=target_language,
            pending_chapters=2,
        )
        for index in (1, 2):
            _emit(
                cb,
                "chapter_started",
                index=index,
                title=f"Ch{index}",
                position=index,
                pending_total=2,
            )
            _emit(
                cb,
                "chunk_attempt",
                chapter=index,
                chunk=0,
                total_chunks=1,
                attempt=1,
                ok=not (self.fail_second_chapter and index == 2),
                cached=False,
                passthrough=False,
                reason=None,
            )
            if self.blocked and index == 1:
                await asyncio.sleep(3600)  # 等测试侧 cancel（与真实长请求同形态）
            ok = not (self.fail_second_chapter and index == 2)
            _emit(
                cb,
                "chapter_done",
                index=index,
                title=f"Ch{index}",
                ok=ok,
                reason="" if ok else "块级标签不达标",
                passed_chunks=1 if ok else 0,
                total_chunks=1,
            )
        _emit(cb, "stage_started", stage="toc")
        completed = 1 if self.fail_second_chapter else 2
        _emit(
            cb,
            "job_done",
            completed=completed,
            total=2,
            failed_chapters=["ch02"] if self.fail_second_chapter else [],
            output_file=output_file,
        )
        Path(output_file).write_bytes(b"fake-translated-epub")


@pytest.fixture
def web_dirs(tmp_path):
    return {
        "jobs_db": tmp_path / "jobs.db",
        "providers_path": tmp_path / "providers.json",
        "library_dir": tmp_path / "library",
        "outputs_dir": tmp_path / "outputs",
        "log_dir": tmp_path / "logs",
    }


def make_factory(fake):
    return lambda job, provider: fake


def create_provider(client, **overrides):
    body = {
        "name": "测试供应商",
        "base_url": "https://api.example.com/v1",
        "api_key": "sk-secret-marker-9876",
        "model": "test-model",
    }
    body.update(overrides)
    resp = client.post("/api/providers", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


def upload_sample(client, sample_epub: Path, **data):
    payload = data or {"target_lang": "zh"}
    return client.post(
        "/api/batches",
        data=payload,
        files=[
            (
                "files",
                (sample_epub.name, sample_epub.read_bytes(), "application/epub+zip"),
            )
        ],
    )


def wait_for_status(client, job_id, statuses, timeout=10.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        resp = client.get(f"/api/jobs/{job_id}")
        assert resp.status_code == 200, resp.text
        last = resp.json()
        if last["status"] in statuses:
            return last
        time.sleep(0.05)
    raise AssertionError(f"job 未在超时内达到 {statuses}，最后状态={last}")


class TestProviderStore:
    def test_create_masks_key_and_persists_atomically(self, tmp_path):
        path = tmp_path / "providers.json"
        store = ProviderStore(path)
        profile = store.create(
            "P", "https://api.example.com/v1", "sk-secret-marker-9876", "m1"
        )
        public = profile.to_public(True)
        assert public["masked_key"].endswith("9876")
        assert "sk-secret-marker-9876" not in json.dumps(public)
        # 落盘文件可完整解析（原子写不撕裂）
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["profiles"][0]["api_key"] == "sk-secret-marker-9876"
        assert ProviderStore(path).get(profile.id).model == "m1"

    def test_update_empty_key_keeps_existing(self, tmp_path):
        store = ProviderStore(tmp_path / "providers.json")
        profile = store.create(
            "P", "https://api.example.com/v1", "sk-keepme-1234", "m1"
        )
        updated = store.update(profile.id, api_key="", model="m2")
        assert updated.api_key == "sk-keepme-1234"
        assert updated.model == "m2"

    def test_create_rejects_incomplete_without_leaking_key(self, tmp_path):
        store = ProviderStore(tmp_path / "providers.json")
        with pytest.raises(ValueError) as exc:
            store.create("P", "", "sk-secret-marker", "m1")
        assert "sk-secret-marker" not in str(exc.value)


class TestProviderApi:
    def test_crud_and_test_and_activate(self, web_dirs, monkeypatch):
        fake = FakeTranslator()

        async def fake_test(profile):
            return {"ok": True, "error_kind": None, "status": 200}

        monkeypatch.setattr("auto_epub.web.app.test_connection", fake_test)
        app = create_app(**web_dirs, translator_factory=make_factory(fake))
        with TestClient(app) as client:
            created = create_provider(client)
            assert created["is_active"] is True
            assert "sk-secret-marker-9876" not in json.dumps(created)
            pid = created["id"]

            resp = client.post(f"/api/providers/{pid}/test")
            assert resp.status_code == 200
            assert resp.json()["ok"] is True

            resp = client.patch(
                f"/api/providers/{pid}", json={"api_key": "", "model": "m2"}
            )
            assert resp.status_code == 200
            assert resp.json()["model"] == "m2"
            assert resp.json()["masked_key"].endswith("9876")

            second = create_provider(client, name="第二个")
            assert second["is_active"] is False  # 默认不变
            resp = client.post(f"/api/providers/{second['id']}/activate")
            assert resp.json()["is_active"] is True

    def test_import_env(self, web_dirs, monkeypatch):
        from auto_epub.config import ModelProviderConfig

        monkeypatch.setattr(
            "auto_epub.web.providers.get_model_provider",
            lambda override=None: ModelProviderConfig(
                base_url="https://env.example.com/v1",
                api_key="sk-env-4321",
                model="env-model",
            ),
        )
        app = create_app(**web_dirs, translator_factory=make_factory(FakeTranslator()))
        with TestClient(app) as client:
            resp = client.post("/api/providers/import-env")
            assert resp.status_code == 201, resp.text
            body = resp.json()
            assert body["model"] == "env-model"
            assert body["is_active"] is True
            assert "sk-env-4321" not in json.dumps(body)


class TestBatchFlow:
    def test_upload_translate_download(self, web_dirs, sample_epub):
        fake = FakeTranslator()
        app = create_app(**web_dirs, translator_factory=make_factory(fake))
        with TestClient(app) as client:
            create_provider(client)
            resp = upload_sample(client, sample_epub)
            assert resp.status_code == 201, resp.text
            batch = resp.json()
            assert len(batch["jobs"]) == 1
            job = batch["jobs"][0]
            assert job["display_name"] == sample_epub.name

            done = wait_for_status(client, job["id"], {"completed"})
            assert done["completed_chapters"] == 2
            assert done["total_chapters"] == 2
            assert done["has_output"] is True
            assert done["output_file"].endswith("(zh).epub")

            call = fake.calls[0]
            assert call["target_language"] == "zh"
            assert call["resume"] is True
            assert call["translate_toc"] is True

            download = client.get(f"/api/jobs/{job['id']}/download")
            assert download.status_code == 200
            assert download.content == b"fake-translated-epub"

    def test_events_stream_contains_sequence(self, web_dirs, sample_epub):
        app = create_app(**web_dirs, translator_factory=make_factory(FakeTranslator()))
        with TestClient(app) as client:
            create_provider(client)
            batch = upload_sample(client, sample_epub).json()
            job_id = batch["jobs"][0]["id"]
            wait_for_status(client, job_id, {"completed"})
            with client.stream("GET", f"/api/jobs/{job_id}/events") as resp:
                assert resp.status_code == 200
                text = resp.read().decode("utf-8")
            assert "job_started" in text
            assert "chunk_attempt" in text
            assert "job_done" in text
            assert '"seq": 1' in text

    def test_partial_failure_status(self, web_dirs, sample_epub):
        fake = FakeTranslator(fail_second_chapter=True)
        app = create_app(**web_dirs, translator_factory=make_factory(fake))
        with TestClient(app) as client:
            create_provider(client)
            batch = upload_sample(client, sample_epub).json()
            job_id = batch["jobs"][0]["id"]
            done = wait_for_status(client, job_id, {"completed_with_failures"})
            assert done["completed_chapters"] == 1
            assert done["failed_chapters"]  # 标题口径非空
            assert client.get(f"/api/jobs/{job_id}/download").status_code == 200

    def test_invalid_upload_rejected_before_batch(self, web_dirs):
        app = create_app(**web_dirs, translator_factory=make_factory(FakeTranslator()))
        with TestClient(app) as client:
            create_provider(client)
            resp = client.post(
                "/api/batches",
                data={"target_lang": "zh"},
                files=[("files", ("fake.epub", b"not a zip", "application/epub+zip"))],
            )
            assert resp.status_code == 400
            assert client.get("/api/batches").json()["batches"] == []

    def test_duplicate_active_batch_conflict_and_cancel_retry(
        self, web_dirs, sample_epub
    ):
        fake = FakeTranslator(blocked=True)
        app = create_app(**web_dirs, translator_factory=make_factory(fake))
        with TestClient(app) as client:
            create_provider(client)
            batch = upload_sample(client, sample_epub).json()
            job_id = batch["jobs"][0]["id"]
            wait_for_status(client, job_id, {"running"})

            dup = upload_sample(client, sample_epub)
            assert dup.status_code == 409

            resp = client.post(f"/api/jobs/{job_id}/cancel")
            assert resp.status_code == 200
            cancelled = wait_for_status(client, job_id, {"cancelled"})
            assert cancelled["status"] == "cancelled"

            # clear-cache 在终态后放行（走注入的假 CacheManager）
            resp = client.post(f"/api/jobs/{job_id}/clear-cache")
            assert resp.status_code == 200

            # retry 回到 queued/running（仍被 blocked 挂住），再取消收尾
            resp = client.post(f"/api/jobs/{job_id}/retry")
            assert resp.status_code == 200
            assert resp.json()["status"] in ("queued", "running")
            client.post(f"/api/jobs/{job_id}/cancel")
            wait_for_status(client, job_id, {"cancelled"})

    def test_clear_cache_uses_injected_manager_and_guards_active(
        self, web_dirs, sample_epub
    ):
        cache = Mock()
        cache.get_cache_key.return_value = "deadbeef"
        app = create_app(
            **web_dirs,
            translator_factory=make_factory(FakeTranslator()),
            cache_manager_factory=lambda: cache,
        )
        with TestClient(app) as client:
            create_provider(client)
            batch = upload_sample(client, sample_epub).json()
            job_id = batch["jobs"][0]["id"]
            wait_for_status(client, job_id, {"completed"})
            resp = client.post(f"/api/jobs/{job_id}/clear-cache")
            assert resp.status_code == 200
            assert resp.json()["cache_key"] == "deadbeef"
            cache.clear_cache.assert_called_once_with("deadbeef")

    def test_delete_provider_blocked_while_in_use(self, web_dirs, sample_epub):
        fake = FakeTranslator(blocked=True)
        app = create_app(**web_dirs, translator_factory=make_factory(fake))
        with TestClient(app) as client:
            provider = create_provider(client)
            upload_sample(client, sample_epub)
            resp = client.delete(f"/api/providers/{provider['id']}")
            assert resp.status_code == 409


class TestJobStore:
    def test_event_sequence_and_recovery(self, tmp_path):
        store = JobStore(tmp_path / "jobs.db")
        batch_id = store.create_batch(
            {"target_lang": "zh"},
            [
                {
                    "id": "job1",
                    "sha256": "abc",
                    "display_name": "Book.epub",
                    "stored_path": str(tmp_path / "library" / "abc.epub"),
                    "output_path": str(tmp_path / "outputs" / "Book(zh).epub"),
                    "target_lang": "zh",
                }
            ],
        )
        first = store.append_event("job1", "job_started", {"total_chapters": 2})
        second = store.append_event("job1", "chunk_attempt", {"ok": True})
        assert (first["seq"], second["seq"]) == (1, 2)
        assert [e["seq"] for e in store.list_events("job1", after=1)] == [2]

        store.set_status("job1", "running")
        assert store.recover_on_startup() == 1
        assert store.get_job("job1")["status"] == "interrupted"
        assert store.get_batch(batch_id)["jobs"][0]["id"] == "job1"
        store.close()
