"""Tests for cli.py - CLI 行为（不触网、不写真实缓存目录）。"""

import sys
import types
from pathlib import Path

from typer.testing import CliRunner

import auto_epub.cli as cli
from auto_epub import __version__
from auto_epub.cli import app

runner = CliRunner()


class TestTranslateGuards:
    def test_quiet_and_verbose_mutually_exclusive(self):
        result = runner.invoke(app, ["translate", "book.epub", "-l", "zh", "-q", "-v"])
        assert result.exit_code == 1
        assert "不能同时使用" in result.output

    def test_rejects_non_epub_extension_before_any_io(self):
        # 用必然存在的当前目录当参数：存在性检查通过，随后卡在扩展名校验，
        # 全程不需要创建任何临时文件
        result = runner.invoke(app, ["translate", ".", "-l", "zh", "--no-resume"])
        assert result.exit_code == 1
        assert "不是 EPUB 文件" in result.output


class TestClearCommand:
    def test_clear_with_book_requires_language(self):
        result = runner.invoke(app, ["clear", "some.epub"])
        assert result.exit_code == 1
        assert "必须用 -l/--lang" in result.output


class TestWebCommand:
    def test_missing_web_extra_gives_install_hint(self, monkeypatch):
        # sys.modules 里放 None 会让 `import fastapi` 抛 ImportError（确定性模拟未装 extra）
        monkeypatch.setitem(sys.modules, "fastapi", None)
        result = runner.invoke(app, ["web", "--no-open"])
        assert result.exit_code == 1
        assert "uv sync --extra web" in result.output

    def test_missing_frontend_build_gives_build_hint(self, monkeypatch, tmp_path):
        for name in ("fastapi", "uvicorn"):
            monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
        monkeypatch.setattr(cli.shutil, "which", lambda _prog: "/fake/node")
        monkeypatch.setattr(
            cli, "_next_build_marker", lambda _root: tmp_path / "missing-BUILD_ID"
        )
        result = runner.invoke(app, ["web", "--no-open"])
        assert result.exit_code == 1
        assert "pnpm --prefix web run build" in result.output

    def test_next_paths_shape(self):
        marker = cli._next_build_marker(Path("/repo/web"))
        assert marker.name == "BUILD_ID"
        bin_path = cli._next_bin_path(Path("/repo/web"))
        assert bin_path.name == "next"
        assert "node_modules" in bin_path.parts


class TestTranslateConcurrency:
    def test_concurrency_option_passed_to_translator(self, tmp_path, monkeypatch):
        from unittest.mock import AsyncMock, Mock

        book = tmp_path / "book.epub"
        book.write_bytes(b"fake")
        translator = Mock()
        translator.translate_epub = AsyncMock(return_value="out.epub")
        monkeypatch.setattr(cli, "create_translator", lambda **_kw: translator)

        result = runner.invoke(
            app, ["translate", str(book), "-l", "zh", "--concurrency", "3"]
        )
        assert result.exit_code == 0, result.output
        assert translator.translate_epub.call_args.kwargs["concurrency"] == 3

    def test_concurrency_defaults_to_serial(self, tmp_path, monkeypatch):
        from unittest.mock import AsyncMock, Mock

        book = tmp_path / "book.epub"
        book.write_bytes(b"fake")
        translator = Mock()
        translator.translate_epub = AsyncMock(return_value="out.epub")
        monkeypatch.setattr(cli, "create_translator", lambda **_kw: translator)

        result = runner.invoke(app, ["translate", str(book), "-l", "zh"])
        assert result.exit_code == 0, result.output
        assert translator.translate_epub.call_args.kwargs["concurrency"] == 1


class TestVersionCommand:
    def test_prints_version_and_repo(self):
        result = runner.invoke(app, ["version"])
        assert result.exit_code == 0
        assert __version__ in result.output
