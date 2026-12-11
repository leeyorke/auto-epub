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

    def __init__(
        self,
        *,
        blocked=False,
        fail_second_chapter=False,
        log_file=None,
        live_log_path=None,
        live_log_backfill=False,
    ):
        self.blocked = blocked
        self.fail_second_chapter = fail_second_chapter
        self.live_log_path = live_log_path
        self.live_log_backfill = live_log_backfill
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
        concurrency=1,
    ):
        self.calls.append(
            {
                "input_file": input_file,
                "target_language": target_language,
                "translate_images": translate_images,
                "translate_toc": translate_toc,
                "resume": resume,
                "output_file": output_file,
                "concurrency": concurrency,
            }
        )
        if self.live_log_path is not None:
            # 运行中就已经落盘的日志（真实引擎的形态）：回填开关决定 worker
            # 能否在首个事件后把 log_file 写进任务行
            Path(self.live_log_path).write_text(
                "运行中日志行\n第二行日志\n", encoding="utf-8"
            )
            if self.live_log_backfill:
                self.logger.log_file = str(self.live_log_path)
        cb = progress_callback
        _emit(
            cb,
            "job_started",
            total_chapters=2,
            source_lang="en",
            target_lang=target_language,
            pending_chapters=2,
            total_chunks=2,
            chapter_chunk_totals={"1": 1, "2": 1},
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
                "chunk_started",
                chapter=index,
                chunk=0,
                total_chunks=1,
                attempt=1,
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


class ScriptedChunkTranslator:
    """块计数探针：失败→重试通过→重复通过→缓存命中→透传的混合序列。

    worker 的 completed_chunks 只按 (章,块) 首次通过去重递增：
    本脚本的唯一通过块应数出 3（(1,0)、(1,1)、(2,0)），重复通过不计。
    """

    def __init__(self):
        self.logger = SimpleNamespace(log_file=None)
        self.calls = []

    async def translate_epub(self, **kwargs):
        self.calls.append(kwargs)
        cb = kwargs.get("progress_callback")
        output_file = kwargs.get("output_file")
        _emit(
            cb,
            "job_started",
            total_chapters=2,
            source_lang="en",
            target_lang=kwargs.get("target_language"),
            pending_chapters=2,
            total_chunks=3,
            chapter_chunk_totals={"1": 2, "2": 1},
        )
        sequence = [
            # (章, 块, 尝试, ok, cached, passthrough)
            (1, 0, 1, False, False, False),
            (1, 0, 2, True, False, False),
            (1, 0, 3, True, False, False),  # 重复通过（引擎不会真发，worker 须去重）
            (1, 1, 0, True, True, False),
            (2, 0, 0, True, False, True),
        ]
        for chapter, chunk, attempt, ok, cached, passthrough in sequence:
            _emit(
                cb,
                "chunk_attempt",
                chapter=chapter,
                chunk=chunk,
                total_chunks=2 if chapter == 1 else 1,
                attempt=attempt,
                ok=ok,
                cached=cached,
                passthrough=passthrough,
                reason=None if ok else "块级标签不达标",
            )
        for index in (1, 2):
            _emit(
                cb,
                "chapter_done",
                index=index,
                title=f"Ch{index}",
                ok=True,
                reason="",
                passed_chunks=2 if index == 1 else 1,
                total_chunks=2 if index == 1 else 1,
            )
        _emit(
            cb,
            "job_done",
            completed=2,
            total=2,
            failed_chapters=[],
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


class TestCorsLoopbackOnly:
    """SSE 直连的 CORS 面：只放行回环来源，禁止 `*`（无鉴权 API 不对公网开放）。"""

    def test_loopback_origin_allowed_external_denied(self, web_dirs):
        app = create_app(**web_dirs, translator_factory=make_factory(FakeTranslator()))
        with TestClient(app) as client:
            resp = client.get(
                "/api/health", headers={"Origin": "http://127.0.0.1:3496"}
            )
            assert resp.headers.get("access-control-allow-origin") == (
                "http://127.0.0.1:3496"
            )

            resp = client.get(
                "/api/health", headers={"Origin": "https://evil.example.com"}
            )
            assert resp.headers.get("access-control-allow-origin") != (
                "https://evil.example.com"
            )

            resp = client.options(
                "/api/jobs/x/events",
                headers={
                    "Origin": "http://localhost:3496",
                    "Access-Control-Request-Method": "GET",
                },
            )
            assert resp.headers.get("access-control-allow-origin") == (
                "http://localhost:3496"
            )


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

    def test_chunk_progress_counts_first_pass_only(self, web_dirs, sample_epub):
        fake = ScriptedChunkTranslator()
        app = create_app(**web_dirs, translator_factory=make_factory(fake))
        with TestClient(app) as client:
            create_provider(client)
            batch = upload_sample(client, sample_epub).json()
            job_id = batch["jobs"][0]["id"]
            done = wait_for_status(client, job_id, {"completed"})
            assert done["total_chunks"] == 3
            assert done["completed_chunks"] == 3
            assert done["completed_chapters"] == 2

    def test_concurrency_defaults_and_form_override(self, web_dirs, sample_epub):
        fake = FakeTranslator()
        app = create_app(**web_dirs, translator_factory=make_factory(fake))
        with TestClient(app) as client:
            create_provider(client)
            batch = upload_sample(client, sample_epub).json()
            job1 = batch["jobs"][0]
            assert batch["concurrency"] == 3  # settings.WEB_CHUNK_CONCURRENCY
            assert job1["concurrency"] == 3
            wait_for_status(client, job1["id"], {"completed"})
            assert fake.calls[0]["concurrency"] == 3

            resp = upload_sample(client, sample_epub, target_lang="zh", concurrency="5")
            assert resp.status_code == 201, resp.text
            job2 = resp.json()["jobs"][0]
            assert job2["concurrency"] == 5
            wait_for_status(client, job2["id"], {"completed"})
            assert fake.calls[1]["concurrency"] == 5

    def test_event_history_increment_and_limit(self, web_dirs, sample_epub):
        app = create_app(**web_dirs, translator_factory=make_factory(FakeTranslator()))
        with TestClient(app) as client:
            create_provider(client)
            batch = upload_sample(client, sample_epub).json()
            job_id = batch["jobs"][0]["id"]
            wait_for_status(client, job_id, {"completed"})

            resp = client.get(f"/api/jobs/{job_id}/events/history?after=0")
            assert resp.status_code == 200
            events = resp.json()["events"]
            assert [e["seq"] for e in events] == sorted(e["seq"] for e in events)
            assert events[0]["seq"] == 1
            assert events[0]["type"] == "job_started"

            resp = client.get(f"/api/jobs/{job_id}/events/history?after=2&limit=2")
            limited = resp.json()["events"]
            assert [e["seq"] for e in limited] == [3, 4]

            resp = client.get(f"/api/jobs/{job_id}/events/history?after=99999")
            assert resp.json()["events"] == []

            resp = client.get("/api/jobs/nope/events/history")
            assert resp.status_code == 404

    def test_log_readable_while_running_via_stored_stem(self, web_dirs, sample_epub):
        """运行中按存储路径 stem（sha 截断 60）glob 到日志，不依赖回填。"""
        import hashlib

        sha = hashlib.sha256(sample_epub.read_bytes()).hexdigest()
        web_dirs["log_dir"].mkdir(parents=True, exist_ok=True)
        live_log = web_dirs["log_dir"] / f"{sha[:60]}_20261211_120000.log"
        fake = FakeTranslator(blocked=True, live_log_path=live_log)
        app = create_app(**web_dirs, translator_factory=make_factory(fake))
        with TestClient(app) as client:
            create_provider(client)
            batch = upload_sample(client, sample_epub).json()
            job_id = batch["jobs"][0]["id"]
            wait_for_status(client, job_id, {"running"})

            resp = client.get(f"/api/jobs/{job_id}/log")
            assert resp.status_code == 200
            body = resp.json()
            assert "运行中日志行" in body["lines"]
            assert body["log_file"] == live_log.name
            # 未回填模式下任务行 log_file 应仍为空（命中的纯靠 glob）
            assert app.state.store.get_job(job_id)["log_file"] is None

            client.post(f"/api/jobs/{job_id}/cancel")
            wait_for_status(client, job_id, {"cancelled"})

    def test_log_file_backfilled_on_first_event(self, web_dirs, sample_epub):
        """worker 在 job_started 时回填 log_file（双保险的第一条）。"""
        web_dirs["log_dir"].mkdir(parents=True, exist_ok=True)
        live_log = web_dirs["log_dir"] / "backfill_20261211_120000.log"
        fake = FakeTranslator(
            blocked=True, live_log_path=live_log, live_log_backfill=True
        )
        app = create_app(**web_dirs, translator_factory=make_factory(fake))
        with TestClient(app) as client:
            create_provider(client)
            batch = upload_sample(client, sample_epub).json()
            job_id = batch["jobs"][0]["id"]
            wait_for_status(client, job_id, {"running"})
            assert app.state.store.get_job(job_id)["log_file"] == str(live_log)
            resp = client.get(f"/api/jobs/{job_id}/log")
            assert "运行中日志行" in resp.json()["lines"]

            client.post(f"/api/jobs/{job_id}/cancel")
            wait_for_status(client, job_id, {"cancelled"})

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

    def test_upload_over_10mb_accepted(self, web_dirs):
        """>10MB 上传回归：后端上限是 200MB（MAX_UPLOAD_BYTES）。

        背景：经 Next rewrites 代理时 10MB 是 Next 的 middlewareClientMaxBodySize
        默认上限（已在 web/next.config.ts 放宽到 200mb 对齐），后端侧这条
        回归锁住「大文件本身能收下并跑完」；代理侧由手工冒烟探针验证
        （12MB 经 3496 上传应 201）。
        """
        import io
        import zipfile

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr(
                "mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED
            )
            archive.writestr(
                "filler.bin",
                b"x" * (11 * 1024 * 1024),
                compress_type=zipfile.ZIP_STORED,
            )
        payload = buffer.getvalue()
        assert len(payload) > 10 * 1024 * 1024

        app = create_app(**web_dirs, translator_factory=make_factory(FakeTranslator()))
        with TestClient(app) as client:
            create_provider(client)
            resp = client.post(
                "/api/batches",
                data={"target_lang": "zh"},
                files=[("files", ("big.epub", payload, "application/epub+zip"))],
            )
            assert resp.status_code == 201, resp.text[:200]
            job_id = resp.json()["jobs"][0]["id"]
            done = wait_for_status(client, job_id, {"completed"})
            assert done["display_name"] == "big.epub"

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

    def test_existing_db_migrates_new_columns_in_place(self, tmp_path):
        """存量 jobs.db 原地增量迁移：历史任务/事件不丢，新列取默认值。"""
        import sqlite3

        db_path = tmp_path / "jobs.db"
        store = JobStore(db_path)
        store.create_batch(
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
        store.append_event("job1", "job_started", {"total_chapters": 1})
        store.close()

        # 退回旧 schema（去掉本轮新增列），再重新打开触发迁移
        conn = sqlite3.connect(str(db_path))
        for column in ("completed_chunks", "total_chunks", "concurrency"):
            conn.execute(f"ALTER TABLE book_jobs DROP COLUMN {column}")
        conn.execute("ALTER TABLE batches DROP COLUMN concurrency")
        conn.commit()
        conn.close()

        reopened = JobStore(db_path)
        job = reopened.get_job("job1")
        assert job is not None
        assert job["completed_chunks"] == 0
        assert job["total_chunks"] == 0
        assert job["concurrency"] == 1
        assert [e["type"] for e in reopened.list_events("job1")] == ["job_started"]
        assert reopened.get_batch(job["batch_id"])["concurrency"] == 1
        reopened.close()
