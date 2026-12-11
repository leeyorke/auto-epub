"""Tests for translator.py - 编排层（不发 API 的辅助逻辑与状态流转）。"""

import asyncio
import shutil
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ebooklib import epub

from auto_epub.agent_tools import EpubContext
from auto_epub.models import TranslationProgress
from auto_epub.translator import EpubTranslator


def make_translator(cache_manager=None):
    t = EpubTranslator(agent=Mock(), cache_enabled=False)
    t.cache_manager = cache_manager
    return t


def make_context_with_chapters(chapter_ids):
    book = epub.EpubBook()
    chapters = []
    for i, cid in enumerate(chapter_ids, 1):
        ch = epub.EpubHtml(title=f"c{i}", file_name=cid, lang="en")
        ch.content = f"<html><body><p>chapter {i}</p></body></html>".encode()
        book.add_item(ch)
        chapters.append(ch)
    return EpubContext(
        book=book,
        target_language="zh",
        cache_key=None,
        cache_manager=None,
        glossary={},
    )


class TestInit:
    def test_cache_enabled_false_skips_cache_manager(self):
        t = EpubTranslator(agent=Mock(), cache_enabled=False)
        assert t.cache_manager is None

    def test_chunk_agent_defaults_to_none(self):
        t = EpubTranslator(agent=Mock(), cache_enabled=False)
        assert t.chunk_agent is None

    def test_lazy_chunk_agent_creation(self):
        """chunk_agent 为 None 时按目标语言现建（缓存复用，只建一次）。"""
        t = EpubTranslator(agent=Mock(), cache_enabled=False)
        fake_agent = object()
        with patch(
            "auto_epub.client.create_chunk_agent", return_value=fake_agent
        ) as factory:
            first = t._resolve_chunk_agent("zh")
            second = t._resolve_chunk_agent("en")  # 已建过就不再新建
        assert first is fake_agent and second is fake_agent
        factory.assert_called_once_with("zh")

    def test_lazy_chunk_agent_uses_stored_provider(self):
        """Web 路径（provider 已注入）懒建的块 Agent 必须用同一供应商。"""
        from auto_epub.config import ModelProviderConfig

        provider = ModelProviderConfig(
            base_url="https://api.example.com/v1", api_key="k", model="m"
        )
        t = EpubTranslator(agent=Mock(), cache_enabled=False, provider=provider)
        with patch(
            "auto_epub.client.create_chunk_agent", return_value=object()
        ) as factory:
            t._resolve_chunk_agent("zh")
        factory.assert_called_once_with("zh", provider=provider)


class TestPendingChapters:
    def test_excludes_completed(self):
        t = make_translator()
        ctx = make_context_with_chapters(["a.xhtml", "b.xhtml", "c.xhtml"])
        # 匹配键是 chapter.get_id()（内存对象缺省为 chapter_N）
        ids = [c.get_id() for c in ctx.chapters]
        progress = TranslationProgress(
            source_lang="en",
            target_lang="zh",
            total_chapters=3,
            completed_chapters=[ids[1]],
        )
        pending = t._pending_chapters(ctx, progress)
        assert [c.get_name() for _, c in pending] == ["a.xhtml", "c.xhtml"]
        # 索引从 1 开始
        assert [i for i, _ in pending] == [1, 3]

    def test_all_done_returns_empty(self):
        ctx = make_context_with_chapters(["only.xhtml"])
        progress = TranslationProgress(
            source_lang="en",
            target_lang="zh",
            total_chapters=1,
            completed_chapters=[ctx.chapters[0].get_id()],
        )
        assert make_translator()._pending_chapters(ctx, progress) == []


class TestGenerateOutputPath:
    def test_appends_language_before_suffix(self):
        t = make_translator()
        out = t._generate_output_path(r"C:\books\Story.epub", "zh")
        assert out.endswith("Story(zh).epub")

    def test_keeps_directory(self):
        t = make_translator()
        out = t._generate_output_path(r"C:\books\Story.epub", "ja")
        assert out.startswith(r"C:\books")


class TestMarkFailed:
    def test_appends_once_via_update_progress(self):
        t = make_translator(cache_manager=Mock())
        ctx = EpubContext(
            book=epub.EpubBook(),
            target_language="zh",
            cache_key="k",
            cache_manager=t.cache_manager,
            glossary={},
        )
        t._mark_failed(ctx, "ch9")
        mark = t.cache_manager.update_progress.call_args[0][1]
        stub = TranslationProgress(source_lang="en", target_lang="zh", total_chapters=1)
        mark(stub)
        assert stub.failed_chapters == ["ch9"]
        # 幂等：重复标记不重复记录
        mark(stub)
        assert stub.failed_chapters.count("ch9") == 1

    def test_noop_without_cache(self):
        t = make_translator(None)
        ctx = EpubContext(
            book=epub.EpubBook(),
            target_language="zh",
            cache_key=None,
            cache_manager=None,
            glossary={},
        )
        t._mark_failed(ctx, "ch9")  # 不应抛错


class TestRestoreCachedChapters:
    def _setup(self, cached_content="<p>cached</p>"):
        t = make_translator(cache_manager=Mock())
        t.logger = Mock()
        ctx = make_context_with_chapters(["a.xhtml", "b.xhtml"])
        ids = [c.get_id() for c in ctx.chapters]
        progress = TranslationProgress(
            source_lang="en",
            target_lang="zh",
            total_chapters=2,
            completed_chapters=list(ids),
        )
        t.cache_manager.load_chapter.side_effect = lambda key, cid: (
            cached_content if cid == ids[0] else None
        )
        return t, ctx, progress

    def test_restores_cached_and_kicks_out_missing(self):
        """进度说已完成但译文文件丢失 → 踢回待翻译并立即落盘修正。"""
        t, ctx, progress = self._setup()
        t._restore_cached_chapters(ctx, progress, "key")

        a_raw = ctx.chapters[0].get_content().decode("utf-8", errors="ignore")
        assert "cached" in a_raw
        # 缓存缺失的章节：从 completed 移除，--resume 才会重译而不是输出原文
        assert progress.completed_chapters == [ctx.chapters[0].get_id()]
        t.cache_manager.save_progress.assert_called_once()

    def test_disabled_cache_is_noop(self):
        t = make_translator(None)
        t.logger = Mock()
        ctx = make_context_with_chapters(["a.xhtml"])
        progress = TranslationProgress(
            source_lang="en",
            target_lang="zh",
            total_chapters=1,
            completed_chapters=["a.xhtml"],
        )
        t._restore_cached_chapters(ctx, progress, "k")  # 不抛错即通过


class TestClampConcurrency:
    def test_clamps_to_1_to_16(self):
        clamp = EpubTranslator._clamp_concurrency
        assert clamp(0) == 1
        assert clamp(-3) == 1
        assert clamp(1) == 1
        assert clamp(3) == 3
        assert clamp(16) == 16
        assert clamp(99) == 16

    def test_invalid_values_fall_back_to_serial(self):
        clamp = EpubTranslator._clamp_concurrency
        assert clamp(None) == 1
        assert clamp("x") == 1


class _FakeChunkAgent:
    """块级假 Agent：在 run 内记录在飞峰值，返回标签齐全的译文。"""

    def __init__(self, output="<p>译文块。</p>", delay=0.03):
        self.output = output
        self.delay = delay
        self.in_flight = 0
        self.peak = 0

    async def run(self, prompt, **_kwargs):
        self.in_flight += 1
        self.peak = max(self.peak, self.in_flight)
        try:
            await asyncio.sleep(self.delay)
        finally:
            self.in_flight -= 1
        return SimpleNamespace(
            output=self.output,
            all_messages=lambda: [],
            usage=lambda: SimpleNamespace(input_tokens=1, output_tokens=1, requests=1),
        )


def _write_multi_chapter_epub(path, chapters=3, paragraphs=3, words=2500):
    """每章塞足够长的段落，逼切分器切成多块（供跨章并发峰值探针）。"""
    book = epub.EpubBook()
    book.set_identifier("concurrent-book")
    book.set_title("Concurrent Book")
    book.set_language("en")
    items = []
    for ci in range(1, chapters + 1):
        body = "".join(
            "<p>" + ("word " * words) + f" end{ci}-{pi}.</p>"
            for pi in range(paragraphs)
        )
        ch = epub.EpubHtml(
            title=f"Chapter {ci}", file_name=f"ch{ci:02d}.xhtml", lang="en"
        )
        ch.content = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>t</title></head>'
            f"<body>{body}</body></html>"
        ).encode("utf-8")
        book.add_item(ch)
        items.append(ch)
    book.toc = [epub.Link(ch.file_name, ch.title, ch.get_id()) for ch in items]
    book.spine = ["nav"] + items
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    epub.write_epub(str(path), book)
    return path


class TestTranslateEpubProgressAndConcurrency:
    def test_job_started_carries_prescan_chunk_totals(
        self, sample_epub, tmp_path, monkeypatch
    ):
        monkeypatch.setattr("auto_epub.logger.LOG_TO_FILE", False)
        agent = _FakeChunkAgent(
            output="<h1>标题</h1><p>译文一。</p><p>译文二。</p>", delay=0
        )
        translator = EpubTranslator(
            agent=Mock(), chunk_agent=agent, cache_enabled=False
        )
        events = []
        out = asyncio.run(
            translator.translate_epub(
                str(sample_epub),
                "zh",
                translate_toc=False,
                resume=False,
                output_file=str(tmp_path / "out.epub"),
                progress_callback=events.append,
            )
        )
        started = next(e for e in events if e.type == "job_started")
        done = [e for e in events if e.type == "chapter_done"]
        assert started.payload["total_chunks"] >= 1
        assert started.payload["chapter_chunk_totals"] == {
            "1": done[0].payload["total_chunks"]
        }
        assert started.payload["total_chunks"] == sum(
            e.payload["total_chunks"] for e in done
        )
        assert (tmp_path / "out.epub").exists() or out

    def test_chapter_concurrency_peak_capped_by_semaphore(self, tmp_path, monkeypatch):
        monkeypatch.setattr("auto_epub.logger.LOG_TO_FILE", False)
        book_path = _write_multi_chapter_epub(tmp_path / "big.epub")
        agent = _FakeChunkAgent()
        translator = EpubTranslator(
            agent=Mock(), chunk_agent=agent, cache_enabled=False
        )
        events = []

        async def run():
            return await translator.translate_epub(
                str(book_path),
                "zh",
                translate_toc=False,
                resume=False,
                output_file=str(tmp_path / "big-out.epub"),
                progress_callback=events.append,
                concurrency=3,
            )

        asyncio.run(run())
        assert agent.peak <= 3
        assert agent.peak >= 2  # 确有重叠，不是串行冒充
        started = next(e for e in events if e.type == "job_started")
        assert started.payload["total_chunks"] >= 3
        attempts = [e for e in events if e.type == "chunk_attempt" and e.payload["ok"]]
        assert len(attempts) >= 3

    def test_concurrent_books_write_separate_log_files(
        self, sample_epub, tmp_path, monkeypatch
    ):
        """两个并发 translate_epub（假 Agent）日志行不串文件。"""
        log_dir = tmp_path / "logs"
        monkeypatch.setattr("auto_epub.logger.LOG_DIR", log_dir)
        monkeypatch.setattr("auto_epub.logger.LOG_TO_FILE", True)
        alpha = tmp_path / "alpha.epub"
        beta = tmp_path / "beta.epub"
        shutil.copy(sample_epub, alpha)
        shutil.copy(sample_epub, beta)

        def make(book_path, out_name):
            tr = EpubTranslator(
                agent=Mock(),
                chunk_agent=_FakeChunkAgent(
                    output="<h1>标题</h1><p>译文一。</p><p>译文二。</p>", delay=0.02
                ),
                cache_enabled=False,
            )
            return tr.translate_epub(
                str(book_path),
                "zh",
                translate_toc=False,
                resume=False,
                output_file=str(tmp_path / out_name),
            )

        async def run_both():
            await asyncio.gather(
                make(alpha, "alpha-out.epub"), make(beta, "beta-out.epub")
            )

        asyncio.run(run_both())
        alpha_logs = sorted(log_dir.glob("alpha_*.log"))
        beta_logs = sorted(log_dir.glob("beta_*.log"))
        assert alpha_logs and beta_logs
        assert "日志开始: alpha" in alpha_logs[0].read_text(encoding="utf-8")
        assert "日志开始: beta" in beta_logs[0].read_text(encoding="utf-8")
        assert "beta" not in alpha_logs[0].read_text(encoding="utf-8").splitlines()[0]
