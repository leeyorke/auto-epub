"""FastAPI 后端：供应商档案、批量任务、上传、进度 SSE、译本下载。

仅监听回环（由启动命令控制），无鉴权——安全边界见 docs/webui-feature.md。
浏览器经 Next rewrites 同源访问 `/api/*`；唯独 SSE 事件流直连本服务
（Next rewrites 会缓冲流式响应，实测整段迟到，见改进方案 P1 定案），
因此这里只给回环来源加 CORS：本机进程本就能直连 6680，CORS 不构成
新增暴露面；禁止放行 `*`，局域网化必须另行立项加鉴权。

启动方式：
- 生产：`python main.py web`（见 cli.py）
- 开发：`uv run uvicorn auto_epub.web.app:create_app --factory --port 6680`
"""

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse

from ..settings import (
    JOBS_DB_FILE,
    LIBRARY_DIR,
    LOG_DIR,
    MAX_UPLOAD_BYTES,
    OUTPUTS_DIR,
    PROVIDERS_FILE,
    WEB_CHUNK_CONCURRENCY,
)
from .providers import ProviderStore, test_connection
from .schemas import (
    BatchPublic,
    ClearCacheResult,
    EventHistoryPublic,
    JobEventPublic,
    JobPublic,
    LogTailPublic,
    ProviderCreate,
    ProviderPublic,
    ProviderTestResult,
    ProviderUpdate,
)
from .store import ACTIVE_STATUSES, TERMINAL_STATUSES, JobStore
from .uploads import allocate_output_path, save_upload
from .worker import JobWorker


def _job_public(job: dict) -> JobPublic:
    output_path = Path(job["output_path"]) if job.get("output_path") else None
    has_output = bool(output_path and output_path.exists())
    return JobPublic(
        id=job["id"],
        batch_id=job["batch_id"],
        display_name=job["display_name"],
        target_lang=job["target_lang"],
        provider_id=job.get("provider_id"),
        provider_name=job.get("provider_name"),
        provider_model=job.get("provider_model"),
        status=job["status"],
        completed_chapters=int(job.get("completed_chapters") or 0),
        total_chapters=int(job.get("total_chapters") or 0),
        completed_chunks=int(job.get("completed_chunks") or 0),
        total_chunks=int(job.get("total_chunks") or 0),
        concurrency=int(job.get("concurrency") or 1),
        failed_chapters=list(job.get("failed_chapters") or []),
        current_stage=job.get("current_stage"),
        current_chapter=job.get("current_chapter"),
        current_title=job.get("current_title"),
        current_chunk=job.get("current_chunk"),
        current_total_chunks=job.get("current_total_chunks"),
        error=job.get("error"),
        output_file=output_path.name if has_output and output_path else None,
        has_output=has_output,
        created_at=job["created_at"],
        started_at=job.get("started_at"),
        finished_at=job.get("finished_at"),
    )


def _batch_public(batch: dict) -> BatchPublic:
    return BatchPublic(
        id=batch["id"],
        created_at=batch["created_at"],
        target_lang=batch["target_lang"],
        provider_id=batch.get("provider_id"),
        provider_name=batch.get("provider_name"),
        provider_model=batch.get("provider_model"),
        concurrency=int(batch.get("concurrency") or 1),
        jobs=[_job_public(job) for job in batch.get("jobs", [])],
    )


def _provider_public(store: ProviderStore, profile) -> ProviderPublic:
    active = store.get_active()
    return ProviderPublic(**profile.to_public(bool(active and active.id == profile.id)))


def _event_sse(event: dict) -> str:
    payload = JobEventPublic(**event).model_dump()
    return (
        f"event: {event['type']}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
    )


def create_app(
    jobs_db=None,
    providers_path=None,
    library_dir=None,
    outputs_dir=None,
    translator_factory=None,
    cache_manager_factory=None,
    enable_worker: bool = True,
    log_dir=None,
) -> FastAPI:
    """工厂函数（测试可注入临时目录与假 translator；生产走 ~/.auto-epub 默认路径）。"""
    store = JobStore(jobs_db or JOBS_DB_FILE)
    providers = ProviderStore(providers_path or PROVIDERS_FILE)
    library_path = Path(library_dir or LIBRARY_DIR)
    outputs_path = Path(outputs_dir or OUTPUTS_DIR)
    library_path.mkdir(parents=True, exist_ok=True)
    outputs_path.mkdir(parents=True, exist_ok=True)
    worker = JobWorker(store, providers, translator_factory=translator_factory)
    log_path_dir = Path(log_dir or LOG_DIR)

    def _cache_manager():
        if cache_manager_factory is not None:
            return cache_manager_factory()
        from ..cache_manager import CacheManager

        return CacheManager()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if enable_worker:
            await worker.start()
        try:
            yield
        finally:
            if enable_worker:
                await worker.stop()
            store.close()

    app = FastAPI(title="auto-epub WebUI", lifespan=lifespan)
    # 只放行回环来源（SSE 直连用）：任意本机进程本来就能直连 6680，
    # 这条正则不新增暴露面；切勿改 `*`——那等于把无鉴权的 API 开给所有网站。
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Last-Event-ID"],
        allow_credentials=False,
    )
    app.state.store = store
    app.state.providers = providers
    app.state.worker = worker

    # ---------- health ----------

    @app.get("/api/health")
    async def health() -> dict:
        return {"status": "ok"}

    # ---------- providers ----------

    @app.get("/api/providers")
    async def list_providers() -> dict:
        return {
            "providers": [
                _provider_public(providers, p).model_dump() for p in providers.list()
            ]
        }

    @app.post("/api/providers", status_code=201)
    async def create_provider(body: ProviderCreate) -> ProviderPublic:
        try:
            profile = providers.create(
                body.name, body.base_url, body.api_key, body.model
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return _provider_public(providers, profile)

    @app.post("/api/providers/import-env", status_code=201)
    async def import_env_provider() -> ProviderPublic:
        try:
            profile = providers.import_from_env()
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return _provider_public(providers, profile)

    @app.get("/api/providers/{provider_id}")
    async def get_provider(provider_id: str) -> ProviderPublic:
        profile = providers.get(provider_id)
        if profile is None:
            raise HTTPException(status_code=404, detail="供应商档案不存在")
        return _provider_public(providers, profile)

    @app.patch("/api/providers/{provider_id}")
    async def update_provider(provider_id: str, body: ProviderUpdate) -> ProviderPublic:
        try:
            profile = providers.update(
                provider_id,
                name=body.name,
                base_url=body.base_url,
                api_key=body.api_key,
                model=body.model,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        if profile is None:
            raise HTTPException(status_code=404, detail="供应商档案不存在")
        return _provider_public(providers, profile)

    @app.delete("/api/providers/{provider_id}")
    async def delete_provider(provider_id: str) -> dict:
        if providers.get(provider_id) is None:
            raise HTTPException(status_code=404, detail="供应商档案不存在")
        if store.provider_in_use(provider_id):
            raise HTTPException(
                status_code=409, detail="该供应商正被排队/运行中的任务引用，不能删除"
            )
        providers.delete(provider_id)
        return {"ok": True}

    @app.post("/api/providers/{provider_id}/activate")
    async def activate_provider(provider_id: str) -> ProviderPublic:
        profile = providers.activate(provider_id)
        if profile is None:
            raise HTTPException(status_code=404, detail="供应商档案不存在")
        return _provider_public(providers, profile)

    @app.post("/api/providers/{provider_id}/test")
    async def test_provider(provider_id: str) -> ProviderTestResult:
        profile = providers.get(provider_id)
        if profile is None:
            raise HTTPException(status_code=404, detail="供应商档案不存在")
        return ProviderTestResult(**await test_connection(profile))

    # ---------- batches / jobs ----------

    @app.post("/api/batches", status_code=201)
    async def create_batch(
        files: List[UploadFile] = File(...),
        target_lang: str = Form(...),
        provider_id: Optional[str] = Form(None),
        translate_toc: bool = Form(True),
        translate_images: bool = Form(False),
        resume: bool = Form(True),
        concurrency: Optional[int] = Form(None),
    ) -> BatchPublic:
        target_lang = (target_lang or "").strip()
        if not target_lang:
            raise HTTPException(status_code=400, detail="目标语言不能为空")
        if not files:
            raise HTTPException(status_code=400, detail="至少上传一个 EPUB 文件")
        # 并发数快照到批/任务行：表单未选时用 Web 默认，钳 [1, 16] 防误配
        resolved_concurrency = (
            WEB_CHUNK_CONCURRENCY
            if concurrency is None
            else max(1, min(16, concurrency))
        )

        profile = providers.get(provider_id) if provider_id else providers.get_active()
        if profile is None:
            raise HTTPException(
                status_code=400, detail="尚未配置模型供应商，请先在设置页添加"
            )

        # 1) 全部上传落盘校验；任一文件不合法则整批拒绝（已落盘的去重文件无害保留）。
        saved = []
        seen_sha: dict[str, object] = {}
        try:
            for upload in files:
                item = await save_upload(upload, library_path, MAX_UPLOAD_BYTES)
                if item.sha256 not in seen_sha:
                    seen_sha[item.sha256] = item
                    saved.append(item)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

        # 2) 同「内容 + 语言」已有活跃任务时整批 409。
        conflicts = []
        for item in saved:
            if store.active_job_for(item.sha256, target_lang) is not None:
                conflicts.append(item.display_name)
        if conflicts:
            raise HTTPException(
                status_code=409,
                detail="以下书籍已有进行中的翻译任务，请先取消或等待完成："
                + "、".join(conflicts),
            )

        # 3) 分配互不冲突的输出路径（库中登记 + 本批已分配 + 磁盘已有三重避让）。
        reserved: set[Path] = set()
        jobs = []
        for item in saved:
            candidate = allocate_output_path(
                outputs_path, item.display_name, target_lang, reserved
            )
            while store.output_path_exists(str(candidate)):
                reserved.add(candidate)
                candidate = allocate_output_path(
                    outputs_path, item.display_name, target_lang, reserved
                )
            reserved.add(candidate)
            jobs.append(
                {
                    "id": store.new_job_id(),
                    "sha256": item.sha256,
                    "display_name": item.display_name,
                    "stored_path": str(item.stored_path),
                    "output_path": str(candidate),
                    "provider_id": profile.id,
                    "provider_name": profile.name,
                    "provider_model": profile.model,
                    "provider_base_url": profile.base_url,
                    "target_lang": target_lang,
                    "translate_toc": translate_toc,
                    "translate_images": translate_images,
                    "resume": resume,
                    "concurrency": resolved_concurrency,
                }
            )

        batch_id = store.create_batch(
            {
                "target_lang": target_lang,
                "provider_id": profile.id,
                "provider_name": profile.name,
                "provider_model": profile.model,
                "provider_base_url": profile.base_url,
                "translate_toc": translate_toc,
                "translate_images": translate_images,
                "resume": resume,
                "concurrency": resolved_concurrency,
            },
            jobs,
        )
        for job in jobs:
            await worker.enqueue(job["id"])
        batch = store.get_batch(batch_id)
        assert batch is not None
        return _batch_public(batch)

    @app.get("/api/batches")
    async def list_batches() -> dict:
        return {
            "batches": [_batch_public(b).model_dump() for b in store.list_batches()]
        }

    @app.get("/api/batches/{batch_id}")
    async def get_batch(batch_id: str) -> BatchPublic:
        batch = store.get_batch(batch_id)
        if batch is None:
            raise HTTPException(status_code=404, detail="批次不存在")
        return _batch_public(batch)

    @app.get("/api/jobs/{job_id}")
    async def get_job(job_id: str) -> JobPublic:
        job = store.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        return _job_public(job)

    @app.post("/api/jobs/{job_id}/cancel")
    async def cancel_job(job_id: str) -> JobPublic:
        job = worker.cancel(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        return _job_public(job)

    @app.post("/api/jobs/{job_id}/retry")
    async def retry_job(job_id: str) -> JobPublic:
        if store.get_job(job_id) is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        job = worker.retry(job_id)
        if job is None:
            raise HTTPException(status_code=409, detail="只有已结束的任务可以续译")
        return _job_public(job)

    @app.post("/api/jobs/{job_id}/clear-cache")
    async def clear_job_cache(job_id: str) -> ClearCacheResult:
        job = store.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        if job["status"] in ACTIVE_STATUSES:
            raise HTTPException(status_code=409, detail="任务进行中，不能清缓存")
        cache_manager = _cache_manager()
        cache_key = cache_manager.get_cache_key(job["stored_path"], job["target_lang"])
        cache_manager.clear_cache(cache_key)
        return ClearCacheResult(ok=True, cache_key=cache_key)

    @app.get("/api/jobs/{job_id}/download")
    async def download_job(job_id: str):
        job = store.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        output_path = Path(job["output_path"])
        if not output_path.exists():
            raise HTTPException(status_code=404, detail="译本文件尚未生成")
        return FileResponse(
            output_path,
            filename=output_path.name,
            media_type="application/epub+zip",
        )

    @app.get("/api/jobs/{job_id}/events")
    async def job_events(job_id: str, request: Request, after: int = 0):
        if store.get_job(job_id) is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        last_header = request.headers.get("last-event-id")
        if last_header:
            try:
                after = max(after, int(last_header))
            except ValueError:
                pass

        async def generate():
            queue = worker.subscribe(job_id)
            last = after
            try:
                for event in store.list_events(job_id, after=last):
                    yield _event_sse(event)
                    last = event["seq"]
                while True:
                    job = store.get_job(job_id)
                    terminal = job is not None and job["status"] in TERMINAL_STATUSES
                    if terminal:
                        missed = store.list_events(job_id, after=last)
                        for item in missed:
                            yield _event_sse(item)
                            last = item["seq"]
                        if not missed:
                            break
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=15)
                    except asyncio.TimeoutError:
                        missed = store.list_events(job_id, after=last)
                        for item in missed:
                            yield _event_sse(item)
                            last = item["seq"]
                        if terminal and not missed:
                            break
                        yield ": ping\n\n"
                        continue
                    if event["seq"] <= last:
                        continue
                    yield _event_sse(event)
                    last = event["seq"]
                    if terminal:
                        missed = store.list_events(job_id, after=last)
                        for item in missed:
                            yield _event_sse(item)
                            last = item["seq"]
                        break
            finally:
                worker.unsubscribe(job_id, queue)

        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/jobs/{job_id}/events/history", response_model=EventHistoryPublic)
    async def job_event_history(
        job_id: str, after: int = 0, limit: int = 200
    ) -> EventHistoryPublic:
        """事件历史增量拉取：SSE 的轮询兜底通道（普通 JSON，无流式缓冲问题）。

        前端 SSE 与 3 秒历史轮询双通道常开、按 seq 去重合并；任务终态且
        after 追平返回空后前端停轮询。limit 上限 1000 防呆。
        """
        if store.get_job(job_id) is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        after = max(0, after)
        limit = max(1, min(1000, limit))
        return EventHistoryPublic(
            events=[
                JobEventPublic(**event)
                for event in store.list_events(job_id, after=after, limit=limit)
            ]
        )

    @app.get("/api/jobs/{job_id}/log")
    async def job_log(job_id: str, tail: int = 200) -> LogTailPublic:
        job = store.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        tail = max(1, min(tail, 500))
        log_path: Optional[Path] = None
        recorded = job.get("log_file")
        if recorded and Path(recorded).exists():
            log_path = Path(recorded)
        elif log_path_dir.is_dir():
            # 解析顺序：①已回填的 log_file；②按存储路径 stem——Web 任务的
            # 输入是 library/{sha256}.epub，日志器以其 stem（64 位哈希截到
            # 60 字符，与 logger 的 safe_name 规则对齐）命名，按展示名永远
            # 找不到（旧口径的 bug：运行中日志恒空、翻完回填后才有）；
            # ③展示名 stem 仅作最后兜底（覆盖 CLI 来的同名日志）。
            for stem_source in (job.get("stored_path"), job.get("display_name")):
                if not stem_source:
                    continue
                stem = Path(stem_source).stem
                safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in stem)[
                    :60
                ]
                if not safe:
                    continue
                candidates = sorted(
                    log_path_dir.glob(f"{safe}_*.log"),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                if candidates:
                    log_path = candidates[0]
                    break
        if log_path is None:
            return LogTailPublic(lines=[], log_file=None)
        try:
            lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return LogTailPublic(lines=[], log_file=log_path.name)
        return LogTailPublic(lines=lines[-tail:], log_file=log_path.name)

    return app
