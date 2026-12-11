"""Tests for chunk_translator.py - 块级翻译核心逻辑。

纯函数与内存态 EpubContext 覆盖：输出清理、术语块、接力包、校验器，
以及 translate_one_chunk 的缓存命中 / 无文本透传两条分支（不发 API）。
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ebooklib import epub

import auto_epub.chunk_translator as ct
from auto_epub.agent_tools import EpubContext
from auto_epub.chunk_translator import (
    _SRC_BEGIN,
    _SRC_END,
    TERMS_BLOCK_BEGIN,
    TERMS_BLOCK_END,
    build_chunk_prompt,
    build_carryover,
    clean_model_html,
    has_translatable_text,
    parse_terms_block,
    split_terms_block,
    translate_chapter_chunks,
    translate_one_chunk,
    validate_chunk,
)


def make_context(chunks_by_chapter=None):
    """构建一个内存态 EpubContext（book 只有元数据，分块状态手工注入）。"""
    book = epub.EpubBook()
    ch = epub.EpubHtml(title="c", file_name="ch01.xhtml", lang="en")
    ch.content = b"<html><body><p>x</p></body></html>"
    book.add_item(ch)
    ctx = EpubContext(
        book=book,
        target_language="zh",
        cache_key="k",
        cache_manager=None,
        glossary={},
    )
    for idx, chunks in (chunks_by_chapter or {}).items():
        ctx.chapter_chunks[idx] = chunks
        ctx.chunk_translations[idx] = {}
    return ctx


# ---------------------------------------------------------------------------
# clean_model_html
# ---------------------------------------------------------------------------


class TestCleanModelHtml:
    def test_plain_passthrough(self):
        assert clean_model_html("<p>Hello</p>") == "<p>Hello</p>"

    def test_strips_markdown_fence(self):
        raw = "```html\n<p>你好</p>\n```"
        assert clean_model_html(raw) == "<p>你好</p>"

    def test_strips_bare_fence_language(self):
        raw = "```\n<p>你好</p>\n```"
        assert clean_model_html(raw) == "<p>你好</p>"

    def test_unclosed_fence_takes_body_after_first_line(self):
        raw = "```html\n<p>你好</p>"
        assert clean_model_html(raw) == "<p>你好</p>"

    def test_unclosed_fence_single_line_is_empty(self):
        # 只有开围栏且没有换行：无法取出正文，宁可清空也不能把 ``` 写进书里
        assert clean_model_html("```html") == ""

    def test_strips_preamble_before_first_tag(self):
        raw = "以下是译文：\n<p>你好</p>"
        assert clean_model_html(raw, source="<p>Hello</p>") == "<p>你好</p>"

    def test_no_preamble_strip_for_plain_source(self):
        # 原文本身没有标签时不能按 "<" 截断，否则整块译文会被清空
        raw = "Plain translation."
        assert clean_model_html(raw, source="Plain source") == "Plain translation."

    def test_removes_source_boundary_markers(self):
        raw = f"{_SRC_BEGIN}\n<p>x</p>\n{_SRC_END}"
        assert clean_model_html(raw) == "<p>x</p>"

    def test_empty_and_none(self):
        assert clean_model_html("") == ""
        assert clean_model_html(None) == ""


# ---------------------------------------------------------------------------
# has_translatable_text
# ---------------------------------------------------------------------------


class TestHasTranslatableText:
    def test_closing_tags_only(self):
        assert has_translatable_text("</section></div></body>") is False

    def test_numbers_only(self):
        assert has_translatable_text("<td>123</td><td>45</td>") is False

    def test_entities_only(self):
        assert has_translatable_text("<p>&#160;&amp;</p>") is False

    def test_letters_present(self):
        assert has_translatable_text("<p>Hello world</p>") is True

    def test_any_alphabet_counts(self):
        # 目标语言任意，isalpha 不限语种
        assert has_translatable_text("<p>Привет</p>") is True


# ---------------------------------------------------------------------------
# split_terms_block / parse_terms_block
# ---------------------------------------------------------------------------


class TestSplitTermsBlock:
    def test_no_terms_block_passthrough(self):
        body, terms = split_terms_block("<p>正文</p>")
        assert body == "<p>正文</p>"
        assert terms == ""

    def test_complete_block_removed(self):
        translated = f"<p>正文</p>{TERMS_BLOCK_BEGIN}\nA=B\n{TERMS_BLOCK_END}"
        body, terms = split_terms_block(translated)
        assert body == "<p>正文</p>"
        assert terms == "\nA=B\n"

    def test_missing_end_marker_falls_back_to_tail_cut(self):
        # 漏写结束标记时从开始标记切到末尾，宁多勿少
        translated = "<p>正文</p><!--TERMS\nA=B"
        body, terms = split_terms_block(translated)
        assert body == "<p>正文</p>"
        assert terms == "\nA=B"


class TestParseTermsBlock:
    def test_accepts_lines_with_key_in_source(self):
        src = "<p>Julien Sorel met Madame de Renal.</p>"
        found = parse_terms_block("Julien Sorel=于连·索雷尔", src)
        assert found == {"Julien Sorel": "于连·索雷尔"}

    def test_key_normalized_whitespace_matches_multiline_source(self):
        # EPUB 原文里跨行断词很常见："Madame de\n    Renal"
        src = "<p>Madame de\n    Renal came.</p>"
        found = parse_terms_block("Madame de Renal=德·雷纳夫人", src)
        assert found == {"Madame de Renal": "德·雷纳夫人"}

    def test_rejects_hallucinated_keys(self):
        # 键没出现在原文里：模型幻觉，必须挡掉
        found = parse_terms_block("Imaginary Name=幻想名", "<p>No such name.</p>")
        assert found == {}

    def test_identical_translation_skipped(self):
        found = parse_terms_block("Paris=Paris", "<p>Paris.</p>")
        assert found == {}

    def test_dash_prefix_stripped(self):
        found = parse_terms_block("- Julien=于连", "<p>Julien.</p>")
        assert found == {"Julien": "于连"}

    def test_line_without_equals_skipped(self):
        found = parse_terms_block("just some note", "<p>note</p>")
        assert found == {}

    def test_length_limits(self):
        long_key = "K" * 65
        found = parse_terms_block(f"{long_key}=译名", "<p>" + "K" * 70 + "</p>")
        assert found == {}


# ---------------------------------------------------------------------------
# build_carryover / build_chunk_prompt
# ---------------------------------------------------------------------------


class TestBuildCarryover:
    def test_out_of_range_returns_empty(self):
        ctx = make_context({1: ["<p>a</p>"]})
        assert build_carryover(ctx, 1, 5) == ""

    def test_first_chunk_has_only_matching_terms(self):
        ctx = make_context({1: ["<p>Julien walks</p><p>more</p>"]})
        ctx.glossary = {"Julien": "于连", "Unseen": "没见过"}
        text = build_carryover(ctx, 1, 0)
        # 术语：只带出现在当前块里的键
        assert "Julien" in text and "于连" in text
        assert "Unseen" not in text
        # 第一块没有接缝、没有风格锚点
        assert "上一块的结尾" not in text
        assert "本章开头的译法" not in text

    def test_second_chunk_carries_seam(self):
        ctx = make_context({1: ["<p>prev</p>", "<p>cur</p>"]})
        ctx.chunk_translations[1][0] = "<p>上块译文</p>"
        text = build_carryover(ctx, 1, 1)
        assert "上一块的结尾" in text
        assert "上块译文" in text

    def test_style_anchor_from_third_chunk_onward(self):
        chunks = ["<p>first</p>", "<p>second</p>", "<p>third</p>"]
        ctx = make_context({1: chunks})
        ctx.chunk_translations[1][0] = "<p>首块译文</p>"
        ctx.chunk_translations[1][1] = "<p>第二块译文</p>"
        assert "本章开头的译法" not in build_carryover(ctx, 1, 1)
        assert "本章开头的译法" in build_carryover(ctx, 1, 2)

    def test_budget_cut_drops_everything_when_tiny(self, monkeypatch):
        # 接力包硬上限：预算为 1 时任何一节都装不下，全部砍掉
        ctx = make_context({1: ["<p>a</p>", "<p>b</p>"]})
        ctx.chunk_translations[1][0] = "<p>译文</p>"
        monkeypatch.setattr(ct, "CARRYOVER_MAX_TOKENS", 1)
        assert build_carryover(ctx, 1, 1) == ""

    def test_parallel_seam_uses_adjacent_source_within_wave(self):
        """波内上一块译文不可见：接缝降级为纯原文两侧，绝不伪造译文尾。"""
        ctx = make_context({1: ["<p>alpha tail words</p>", "<p>beta head words</p>"]})
        # 即使上一块译文此刻已在字典里（并发下是同波伙伴），也不许冒充接缝
        ctx.chunk_translations[1][0] = "<p>上块译文不该出现</p>"
        text = build_carryover(ctx, 1, 1, parallel_context=True, wave_chunks={0, 1})
        assert "相邻原文" in text
        assert "不要翻译" in text
        assert "alpha tail words" in text
        assert "beta head words" in text
        assert "上块译文不该出现" not in text
        assert "译文尾部" not in text

    def test_parallel_seam_outside_wave_uses_real_translation(self):
        """上一块不在本波（波次边界）时带真实译文接缝，与串行一致。"""
        ctx = make_context({1: ["<p>prev</p>", "<p>cur</p>"]})
        ctx.chunk_translations[1][0] = "<p>真实上块译文</p>"
        text = build_carryover(ctx, 1, 1, parallel_context=True, wave_chunks={1, 2})
        assert "上一块的结尾" in text
        assert "真实上块译文" in text

    def test_parallel_style_anchor_source_only_in_first_wave(self):
        chunks = ["<p>first chunk source</p>", "<p>second</p>", "<p>third</p>"]
        ctx = make_context({1: chunks})
        ctx.chunk_translations[1][0] = "<p>首块译文不该出现</p>"
        text = build_carryover(ctx, 1, 2, parallel_context=True, wave_chunks={0, 1, 2})
        assert "本章开头的原文" in text
        assert "first chunk source" in text
        assert "首块译文不该出现" not in text
        assert "本章开头的译法" not in text

    def test_parallel_glossary_uses_wave_snapshot(self):
        """术语取波次快照：落快照之后进表的词本波不可见，下波才可见。"""
        ctx = make_context({1: ["<p>Julien walks</p>"]})
        ctx.glossary = {"Julien": "于连·新译名"}
        text = build_carryover(
            ctx,
            1,
            0,
            parallel_context=True,
            glossary_snapshot={"Julien": "于连·快照译名"},
            wave_chunks={0},
        )
        assert "于连·快照译名" in text
        assert "于连·新译名" not in text


class TestBuildChunkPrompt:
    def _ctx(self):
        ctx = make_context({1: ["<p>chunk one</p>", "<p>chunk two</p>"]})
        return ctx

    def test_contains_source_between_markers(self):
        prompt = build_chunk_prompt(self._ctx(), 1, 0, 2, retry=False)
        idx_a = prompt.find(_SRC_BEGIN)
        idx_b = prompt.find(_SRC_END)
        assert 0 < idx_a < idx_b
        assert "<p>chunk one</p>" in prompt[idx_a:idx_b]
        # 边界标记故意不以 "<" 开头，防止剥前言时混进译文
        assert not _SRC_BEGIN.startswith("<")

    def test_mentions_target_language_and_position(self):
        prompt = build_chunk_prompt(self._ctx(), 1, 0, 2, retry=False)
        assert "zh" in prompt
        assert "第 1/2 块" in prompt

    def test_retry_adds_strict_note(self):
        normal = build_chunk_prompt(self._ctx(), 1, 0, 2, retry=False)
        retried = build_chunk_prompt(self._ctx(), 1, 0, 2, retry=True)
        assert "判定不合格" in retried and "判定不合格" not in normal


# ---------------------------------------------------------------------------
# validate_chunk
# ---------------------------------------------------------------------------


class TestValidateChunk:
    def test_empty_translation_rejected(self):
        ok, reason = validate_chunk("<p>src</p>", "   ")
        assert ok is False and reason == "译文为空"

    def test_leaked_tool_call_rejected(self):
        ok, reason = validate_chunk("<p>s</p>", "<p>t</p>\n<tool_call>{}</tool_call>")
        assert ok is False and "工具调用" in reason

    def test_truncated_finish_reason_rejected(self):
        ok, reason = validate_chunk("<p>s</p>", "<p>t</p>", ["length"])
        assert ok is False and "截断" in reason

    def test_balance_passes_even_with_unbalanced_tags(self):
        """刻意不做标签配平检查：半截片段是正常的。"""
        ok, reason = validate_chunk("<section><p>src</p>", "<section><p>译</p>")
        assert ok is True and reason == ""

    def test_missing_block_tags_rejected(self):
        source = "".join(f"<p>Sentence {i} words.</p>" for i in range(10))
        translated = "<p>只有一段。</p>"
        ok, reason = validate_chunk(source, translated)
        assert ok is False
        assert "块级标签" in reason

    def test_inline_tag_loss_warns_but_passes(self):
        """内联标签吞掉不阻塞收下，只在说明里点名。"""
        source = (
            "<p>One <a href='#x'>link</a>.</p>"
            "<p>Two <a href='#y'>link</a>.</p>"
            "<p>Three <a href='#z'>link</a>.</p>"
        )
        translated = "<p>一。</p><p>二。</p><p>三。</p>"  # 3 个 <a> 全吞
        ok, reason = validate_chunk(source, translated)
        assert ok is True
        assert "内联标签" in reason

    def test_partial_inline_loss_within_ratio_passes_silently(self):
        source = "<p>A <em>x</em></p><p>B <em>y</em></p><p>C <em>z</em></p>"
        lost_one = "<p>甲 <em>x</em></p><p>乙 <em>y</em></p><p>丙</p>"
        # 丢了 1/3 内联 <em>：(2/3)=0.67 < 0.8 会告警；这里验证告警路径不拦截
        ok, reason = validate_chunk(source, lost_one)
        assert ok is True

    def test_img_counts_as_block_tag(self):
        source = "<p>x</p><img src='a.png'/>"
        translated = "<p>y</p>"
        ok, reason = validate_chunk(source, translated)
        assert ok is False  # 丢图也是内容缺失，比例 1/2 < 0.8


# ---------------------------------------------------------------------------
# translate_one_chunk 的两条零 API 分支
# ---------------------------------------------------------------------------


def _context_for_translate(cache_manager=None):
    book = epub.EpubBook()
    ch = epub.EpubHtml(title="c", file_name="ch01.xhtml", lang="en")
    ch.content = b"<html><body><p>x</p></body></html>"
    book.add_item(ch)
    ctx = EpubContext(
        book=book,
        target_language="zh",
        cache_key="ck",
        cache_manager=cache_manager,
        glossary={},
    )
    ctx.chapter_chunks[1] = []
    ctx.chunk_translations[1] = {}
    return ctx


class TestTranslateOneChunkNoApiBranches:
    def test_cache_hit_never_calls_agent(self):
        cache = Mock()
        cache.load_chunk.return_value = "<p>缓存译文</p>"
        ctx = _context_for_translate(cache_manager=cache)
        ctx.chapter_chunks[1] = ["<p>Hello</p>"]
        agent = Mock()
        agent.run = Mock(side_effect=AssertionError("不应发请求"))

        done = asyncio.run(translate_one_chunk(agent, ctx, 1, 0, 1))
        assert done is True
        assert ctx.chunk_translations[1][0] == "<p>缓存译文</p>"
        agent.run.assert_not_called()

    def test_non_translatable_chunk_passthrough_without_request(self):
        ctx = _context_for_translate()
        ctx.chapter_chunks[1] = ["</section></div>"]
        agent = Mock()
        agent.run = Mock(side_effect=AssertionError("不应发请求"))

        done = asyncio.run(translate_one_chunk(agent, ctx, 1, 0, 1))
        assert done is True
        assert ctx.chunk_translations[1][0] == "</section></div>"
        agent.run.assert_not_called()

    def test_exhausted_retry_budget_logs_and_fails_without_request(self):
        ctx = _context_for_translate()
        ctx.chapter_chunks[1] = ["<p>Hello</p>"]
        # 跨章级重试累计的额度已用尽（红线 8）
        for _ in range(ct.MAX_CHUNK_RETRIES + 1):
            ctx.record_attempt(1, 0)
        agent = Mock()
        agent.run = Mock(side_effect=AssertionError("额度用尽后不应再请求"))

        done = asyncio.run(translate_one_chunk(agent, ctx, 1, 0, 1))
        assert done is False
        agent.run.assert_not_called()


class TestChunkProgressCallback:
    """进度回调必须与 chunk_result 同点发出（红线 9 在 Web 侧的落地口径）。"""

    def test_cache_hit_emits_event(self):
        cache = Mock()
        cache.load_chunk.return_value = "<p>缓存译文</p>"
        ctx = _context_for_translate(cache_manager=cache)
        ctx.chapter_chunks[1] = ["<p>Hello</p>"]
        events = []

        done = asyncio.run(
            translate_one_chunk(Mock(), ctx, 1, 0, 1, progress_callback=events.append)
        )
        assert done is True
        assert len(events) == 1
        assert events[0].type == "chunk_attempt"
        assert events[0].payload["cached"] is True
        assert events[0].payload["ok"] is True
        assert events[0].payload["attempt"] == 0

    def test_exhausted_budget_emits_failed_event_without_request(self):
        ctx = _context_for_translate()
        ctx.chapter_chunks[1] = ["<p>Hello</p>"]
        for _ in range(ct.MAX_CHUNK_RETRIES + 1):
            ctx.record_attempt(1, 0)
        events = []

        done = asyncio.run(
            translate_one_chunk(Mock(), ctx, 1, 0, 1, progress_callback=events.append)
        )
        assert done is False
        assert len(events) == 1
        assert events[0].payload["ok"] is False
        assert "额度" in events[0].payload["reason"]

    def test_cancelled_error_propagates_instead_of_retrying(self):
        """Web 取消走 task.cancel()：CancelledError 必须穿透块循环而不是被当普通失败重试。"""
        ctx = _context_for_translate()
        ctx.chapter_chunks[1] = ["<p>Hello</p>"]
        agent = Mock()
        agent.run = Mock(side_effect=asyncio.CancelledError())
        events = []

        with pytest.raises(asyncio.CancelledError):
            asyncio.run(
                translate_one_chunk(
                    agent, ctx, 1, 0, 1, progress_callback=events.append
                )
            )
        # 发起请求前先有一条 chunk_started，随后才是取消留痕的那次 chunk_attempt
        assert [e.type for e in events] == ["chunk_started", "chunk_attempt"]
        assert events[1].payload["ok"] is False
        assert events[1].payload["reason"] == "任务已取消"
        agent.run.assert_called_once()

    def test_raising_callback_does_not_break_translation(self):
        ctx = _context_for_translate()
        ctx.chapter_chunks[1] = ["</section></div>"]

        def boom(_event):
            raise RuntimeError("回调炸了")

        done = asyncio.run(
            translate_one_chunk(Mock(), ctx, 1, 0, 1, progress_callback=boom)
        )
        assert done is True
        assert ctx.chunk_translations[1][0] == "</section></div>"


class _PeakTrackingAgent:
    """假块 Agent：在 run 里自增在飞计数并记录峰值（调度上限的验收探针）。"""

    def __init__(self, output="<p>译文块。</p>", delay=0.05):
        self.output = output
        self.delay = delay
        self.in_flight = 0
        self.peak = 0
        self.prompts = []

    async def run(self, prompt, **_kwargs):
        self.in_flight += 1
        self.peak = max(self.peak, self.in_flight)
        self.prompts.append(prompt)
        try:
            await asyncio.sleep(self.delay)
        finally:
            self.in_flight -= 1
        return SimpleNamespace(
            output=self.output,
            all_messages=lambda: [],
            usage=lambda: SimpleNamespace(input_tokens=1, output_tokens=1, requests=1),
        )


class TestChunkStartedEvent:
    def test_model_attempt_emits_started_before_attempt(self):
        ctx = _context_for_translate()
        ctx.chapter_chunks[1] = ["<p>Hello world.</p>"]
        agent = _PeakTrackingAgent(output="<p>你好世界。</p>", delay=0)
        events = []

        done = asyncio.run(
            translate_one_chunk(agent, ctx, 1, 0, 1, progress_callback=events.append)
        )
        assert done is True
        assert [e.type for e in events] == ["chunk_started", "chunk_attempt"]
        assert events[0].payload == {
            "chapter": 1,
            "chunk": 0,
            "total_chunks": 1,
            "attempt": 1,
        }

    def test_zero_api_branches_do_not_emit_started(self):
        # 缓存命中 / 透传 / 额度耗尽不发请求：只有 chunk_attempt，无 chunk_started
        ctx = _context_for_translate()
        cache = Mock()
        cache.load_chunk.return_value = "<p>缓存译文</p>"
        ctx.cache_manager = cache
        ctx.chapter_chunks[1] = ["<p>Hello</p>"]
        events = []
        asyncio.run(
            translate_one_chunk(Mock(), ctx, 1, 0, 1, progress_callback=events.append)
        )
        assert [e.type for e in events] == ["chunk_attempt"]


class TestTranslateChapterChunksConcurrency:
    def test_wave_peak_never_exceeds_concurrency_and_results_complete(self):
        ctx = _context_for_translate()
        ctx.chapter_chunks[1] = [
            f"<p>Sentence number {i} with several words.</p>" for i in range(6)
        ]
        ctx.chunk_translations[1] = {}
        agent = _PeakTrackingAgent()
        events = []

        async def run():
            return await translate_chapter_chunks(
                agent,
                ctx,
                1,
                6,
                progress_callback=events.append,
                concurrency=3,
                semaphore=asyncio.Semaphore(3),
            )

        passed, total = asyncio.run(run())
        assert (passed, total) == (6, 6)
        # 硬上限：信号量兜底从不超 3；且确有重叠（不是串行冒充并发）
        assert agent.peak <= 3
        assert agent.peak >= 2
        # 每块译文齐全且按块号拼装（完成顺序不影响装配）
        assert ctx.assembled_translation(1) == "<p>译文块。</p>" * 6
        started = [e for e in events if e.type == "chunk_started"]
        attempts = [e for e in events if e.type == "chunk_attempt"]
        assert len(started) == 6
        assert len(attempts) == 6
        assert all(e.payload["ok"] for e in attempts)

    def test_serial_path_still_sequential_by_default(self):
        ctx = _context_for_translate()
        ctx.chapter_chunks[1] = ["<p>One.</p>", "<p>Two.</p>"]
        ctx.chunk_translations[1] = {}
        agent = _PeakTrackingAgent(delay=0.01)

        passed, total = asyncio.run(translate_chapter_chunks(agent, ctx, 1, 2))
        assert (passed, total) == (2, 2)
        assert agent.peak == 1
