"""单 worker 任务队列：FIFO 串行执行书籍翻译（书级并发写死 1）。

书与书之间仍全局串行：不是日志单例挡着了（那关已用 ContextVar 隔离），而是
多书并行还欠缓存临时名唯一化与日志线程传播实测，列在改进方案 P3。
本期放开的是「书内并发」：每本任务按其 concurrency 快照（表单 >
settings.WEB_CHUNK_CONCURRENCY）把块/章并行交给引擎（信号量兜底在飞上限）。
本文件只管队列、取消与事件转发，不碰任何翻译逻辑。
"""

import asyncio
import contextlib
from pathlib import Path
from typing import Callable, Dict, Optional, Set

from ..config import ModelProviderConfig, get_model_provider
from ..models import ProgressEvent
from ..settings import WEB_CHUNK_CONCURRENCY
from .providers import ProviderStore
from .store import TERMINAL_STATUSES, JobStore

# translator 工厂签名：(job_dict, 已校验的供应商配置) -> 有 async translate_epub 的对象。
# 测试通过它注入假翻译器；默认走真实的 create_translator。
TranslatorFactory = Callable[[dict, ModelProviderConfig], object]


def _default_translator_factory(job: dict, provider: ModelProviderConfig):
    from ..client import create_translator

    return create_translator(
        target_language=job["target_lang"],
        cache_enabled=bool(job["resume"]),
        provider=provider,
    )


class JobWorker:
    def __init__(
        self,
        store: JobStore,
        providers: ProviderStore,
        translator_factory: Optional[TranslatorFactory] = None,
    ):
        self.store = store
        self.providers = providers
        self._translator_factory = translator_factory or _default_translator_factory
        self._queue: asyncio.Queue = asyncio.Queue()
        self._consumer: Optional[asyncio.Task] = None
        self._running: Dict[str, asyncio.Task] = {}
        self._subscribers: Dict[str, Set[asyncio.Queue]] = {}

    # ---------- 生命周期 ----------

    async def start(self) -> None:
        # 启动恢复：重启后残留在 running 的任务置 interrupted（可续译），
        # queued 任务按原样重新入队消费。
        self.store.recover_on_startup()
        queued = [
            job
            for batch in self.store.list_batches(limit=10000)
            for job in batch["jobs"]
            if job["status"] == "queued"
        ]
        for job in sorted(queued, key=lambda j: (j["created_at"], j["id"])):
            self._queue.put_nowait(job["id"])
        self._consumer = asyncio.create_task(self._consume())

    async def stop(self) -> None:
        # 先取消运行中的书籍任务并等它们落终态，再停消费循环。
        # 反过来先 cancel consumer 会把取消信号转嫁给它正 await 的书籍任务、
        # 书籍任务捕获后正常返回，consumer 的取消就被吞掉、重新挂回 queue.get()。
        for task in list(self._running.values()):
            task.cancel()
        if self._running:
            await asyncio.gather(*self._running.values(), return_exceptions=True)
        self._running.clear()
        if self._consumer is not None:
            self._consumer.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._consumer
            self._consumer = None

    async def _consume(self) -> None:
        while True:
            job_id = await self._queue.get()
            try:
                job = self.store.get_job(job_id)
                if job is None or job["status"] != "queued":
                    continue  # 已取消/已处理：跳过不报错
                task = asyncio.create_task(self._run_job(job_id))
                self._running[job_id] = task
                try:
                    await task
                except asyncio.CancelledError:
                    raise
                except Exception:
                    # _run_job 内部已把失败落库；这里只兜底防消费循环死掉。
                    pass
                finally:
                    self._running.pop(job_id, None)
            finally:
                self._queue.task_done()

    # ---------- 对外操作 ----------

    async def enqueue(self, job_id: str) -> None:
        await self._queue.put(job_id)

    def cancel(self, job_id: str) -> Optional[dict]:
        job = self.store.get_job(job_id)
        if job is None:
            return None
        if job["status"] in TERMINAL_STATUSES:
            return job
        if job["status"] == "queued":
            self.store.set_status(job_id, "cancelled")
            self.store.append_event(job_id, "job_cancelled", {})
            return self.store.get_job(job_id)
        # running：标记后取消协程；_run_job 捕获后落 cancelled 终态。
        self.store.set_status(job_id, "cancelling")
        task = self._running.get(job_id)
        if task is not None:
            task.cancel()
        return self.store.get_job(job_id)

    def retry(self, job_id: str) -> Optional[dict]:
        job = self.store.get_job(job_id)
        if job is None or job["status"] not in TERMINAL_STATUSES:
            return None
        self.store.reset_progress(job_id)
        self.store.set_status(job_id, "queued")
        # retry 路径由 API 在事件循环里调用，这里只入队不 await。
        self._queue.put_nowait(job_id)
        return self.store.get_job(job_id)

    # ---------- SSE 订阅 ----------

    def subscribe(self, job_id: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._subscribers.setdefault(job_id, set()).add(queue)
        return queue

    def unsubscribe(self, job_id: str, queue: asyncio.Queue) -> None:
        subscribers = self._subscribers.get(job_id)
        if subscribers:
            subscribers.discard(queue)
            if not subscribers:
                self._subscribers.pop(job_id, None)

    def _broadcast(self, job_id: str, event: dict) -> None:
        for queue in list(self._subscribers.get(job_id, ())):
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait(event)

    # ---------- 单本执行 ----------

    def _record_event(
        self, job_id: str, event_type: str, payload: dict, run_state: dict
    ) -> dict:
        recorded = self.store.append_event(job_id, event_type, payload)
        self._broadcast(job_id, recorded)
        self._apply_event_to_job(job_id, event_type, payload, run_state)
        return recorded

    def _apply_event_to_job(
        self, job_id: str, event_type: str, payload: dict, run_state: dict
    ) -> None:
        if event_type == "job_started":
            total = int(payload.get("total_chapters") or 0)
            pending = int(payload.get("pending_chapters") or 0)
            # 续译时前面已完成的章节不在 pending 里、不会再发 chapter_done，
            # 起始完成数按差值预置，总进度才不回退。
            run_state["completed"] = max(total - pending, 0)
            run_state["total"] = total
            # 块口径分母 = 本轮待翻块数（引擎开跑前预扫描）；缺失时 0（老引擎
            # 兼容），前端回落章口径。本轮已过块集合清零，计数按首次通过去重。
            run_state["passed_chunks"] = set()
            fields: dict = {
                "total_chapters": total,
                "completed_chapters": run_state["completed"],
                "total_chunks": int(payload.get("total_chunks") or 0),
                "completed_chunks": 0,
                "current_stage": None,
            }
            # 日志文件在首个事件时就回填（不等整本结束的 finally）：运行中
            # 日志端点靠它（与按存储 stem 的 glob 兜底构成双保险）
            translator = run_state.get("translator")
            logger = getattr(translator, "logger", None) if translator else None
            log_file = getattr(logger, "log_file", None) if logger else None
            if log_file:
                fields["log_file"] = str(log_file)
            self.store.update_job(job_id, **fields)
        elif event_type == "chapter_started":
            self.store.update_job(
                job_id,
                current_stage="chapters",
                current_chapter=payload.get("index"),
                current_title=payload.get("title"),
                current_chunk=None,
                current_total_chunks=None,
            )
        elif event_type == "chunk_started":
            self.store.update_job(
                job_id,
                current_stage="chapters",
                current_chapter=payload.get("chapter"),
                current_chunk=payload.get("chunk"),
                current_total_chunks=payload.get("total_chunks"),
            )
        elif event_type == "chunk_attempt":
            self.store.update_job(
                job_id,
                current_stage="chapters",
                current_chunk=payload.get("chunk"),
                current_total_chunks=payload.get("total_chunks"),
            )
            # 块计数分子 = 本轮首次通过校验的块数（失败不计、重试通过只计
            # 一次、缓存命中与透传同样算「处理完毕」）。只做展示口径，
            # 不参与终态判定（不完整章节仍不许标记完成，红线不变）。
            if payload.get("ok"):
                key = (payload.get("chapter"), payload.get("chunk"))
                if key[0] is not None and key[1] is not None:
                    passed_chunks = run_state.setdefault("passed_chunks", set())
                    if key not in passed_chunks:
                        passed_chunks.add(key)
                        self.store.increment_completed_chunks(job_id)
        elif event_type == "chapter_done":
            if payload.get("ok"):
                run_state["completed"] = run_state.get("completed", 0) + 1
                self.store.increment_completed(job_id)
            else:
                failed = list(run_state.get("failed_titles", []))
                label = payload.get("title") or f"章节 {payload.get('index')}"
                if label not in failed:
                    failed.append(label)
                run_state["failed_titles"] = failed
                self.store.update_job(job_id, failed_chapters=failed)
        elif event_type == "stage_started":
            self.store.update_job(job_id, current_stage=payload.get("stage"))
        elif event_type == "job_done":
            run_state["engine_done"] = payload

    async def _run_job(self, job_id: str) -> None:
        job = self.store.get_job(job_id)
        if job is None:
            return
        run_state: dict = {
            "completed": 0,
            "total": 0,
            "failed_titles": [],
            "pending": 0,
            "passed_chunks": set(),
            "translator": None,
        }
        loop = asyncio.get_running_loop()

        def progress_callback(event: ProgressEvent) -> None:
            # 引擎在翻译协程里同步调用本回调；落库是本地 SQLite 直写即可，
            # 广播用 call_soon_threadsafe 投回事件循环，任何线程调用都安全。
            # pending 计数让收尾处能等已投递事件落完再写终态（不然 job_done
            # 可能还没进 run_state，终态就先成了 completed_with_failures）。
            run_state["pending"] += 1

            def _record() -> None:
                try:
                    self._record_event(
                        job_id, event.type, dict(event.payload), run_state
                    )
                finally:
                    run_state["pending"] -= 1

            try:
                loop.call_soon_threadsafe(_record)
            except RuntimeError:
                _record()

        async def _drain_events() -> None:
            for _ in range(1000):
                if run_state["pending"] <= 0:
                    break
                await asyncio.sleep(0)

        self.store.set_status(job_id, "running")
        translator = None
        try:
            profile = (
                self.providers.get(job["provider_id"])
                if job.get("provider_id")
                else None
            )
            if profile is None:
                raise ValueError("供应商档案不存在或已被删除，请重新选择供应商")
            provider = get_model_provider(profile.to_config())

            translator = self._translator_factory(job, provider)
            # 晚绑定引用：job_started 回填 log_file 时回调闭包能摸到它
            run_state["translator"] = translator
            # 并发数是任务行快照（建任务时定格），运行中不受后续设置影响；
            # 缺失时回落 Web 默认，引擎侧还会再钳一次 [1, 16]
            raw_concurrency = job.get("concurrency")
            concurrency = (
                WEB_CHUNK_CONCURRENCY
                if raw_concurrency is None
                else int(raw_concurrency)
            )
            await translator.translate_epub(
                input_file=job["stored_path"],
                target_language=job["target_lang"],
                translate_images=bool(job["translate_images"]),
                translate_toc=bool(job["translate_toc"]),
                resume=bool(job["resume"]),
                output_file=job["output_path"],
                progress_callback=progress_callback,
                concurrency=concurrency,
            )
            # 进度回调经 call_soon_threadsafe 投递，事件可能还在队列里：等落完，
            # 否则终态会先于最后几条 chunk 事件出现（前端按 seq 补发也能兜，但能避免就不欠）。
            await _drain_events()
            self._finish_from_run(job_id, job, run_state, translator)
        except asyncio.CancelledError:
            # 先让已投递的回调事件落库，再记终态事件（广播顺序即落库顺序）。
            await _drain_events()
            with contextlib.suppress(Exception):
                self._record_event(job_id, "job_cancelled", {}, run_state)
            self.store.set_status(job_id, "cancelled")
        except Exception as e:
            message = f"{type(e).__name__}: {e}"
            with contextlib.suppress(Exception):
                self._record_event(
                    job_id,
                    "job_failed",
                    {"error_type": type(e).__name__, "message": str(e)},
                    run_state,
                )
            self.store.set_status(job_id, "failed", error=message)
        finally:
            self.capture_log_file(job_id, translator)

    def _finish_from_run(
        self, job_id: str, job: dict, run_state: dict, translator
    ) -> None:
        engine_done = run_state.get("engine_done") or {}
        if (
            engine_done.get("total") is not None
            and engine_done.get("completed") is not None
        ):
            total = int(engine_done["total"])
            completed = int(engine_done["completed"])
            failed = list(engine_done.get("failed_chapters") or [])
            # 引擎的 failed 名单是章节 id；前端展示以标题更友好，两者并存时优先标题口径
            # （事件计数在续译场景更准：已完成章不重发 chapter_done）。
            failed_titles = run_state.get("failed_titles") or []
            if failed_titles:
                failed = failed_titles
        else:
            total = int(run_state.get("total") or job.get("total_chapters") or 0)
            completed = int(run_state.get("completed") or 0)
            failed = list(run_state.get("failed_titles") or [])
        has_output = Path(job["output_path"]).exists()
        self.store.update_job(
            job_id,
            total_chapters=total,
            completed_chapters=completed,
            failed_chapters=failed,
            current_stage="done" if has_output else None,
        )
        if has_output and total > 0 and completed >= total and not failed:
            status = "completed"
        elif has_output:
            status = "completed_with_failures"
        else:
            status = "failed"
            if not self.store.get_job(job_id)["error"]:  # type: ignore[index]
                self.store.update_job(job_id, error="翻译未生成输出文件")
        self.store.set_status(job_id, status)

    def capture_log_file(self, job_id: str, translator) -> None:
        """把本次诊断日志路径回填到任务行（端点读它给前端尾巴看）。"""
        logger = getattr(translator, "logger", None) if translator is not None else None
        log_file = getattr(logger, "log_file", None) if logger is not None else None
        if log_file:
            self.store.update_job(job_id, log_file=str(log_file))
