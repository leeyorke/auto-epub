"""
命令行接口
"""

import asyncio
import os
import shutil
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Optional

from typer import Argument, Exit, Option, Typer
from typing_extensions import Annotated

from . import __version__
from .client import create_translator
from .logger import ConsoleLevel, get_logger, set_console_level
from .settings import ENABLE_CACHE, TRANSLATE_IMAGES, TRANSLATE_TOC


def _force_utf8_output() -> None:
    """把标准输出改成 UTF-8，并对无法编码的字符降级而不是抛错。

    Windows 控制台默认是 GBK，输出里的 emoji 会让 print 抛
    UnicodeEncodeError 直接中断翻译——重定向到文件时尤其容易触发。
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


_force_utf8_output()

app = Typer(
    name="epub-translator", help="🌍 EPUB 电子书翻译工具 - 支持并发、缓存、图片翻译"
)


@app.command()
def translate(
    file_path: Annotated[str, Argument(help="EPUB 文件路径，例如：'book.epub'")],
    target_language: Annotated[
        str,
        Option(
            "-l",
            "--lang",
            help="目标语言代码，例如：'zh'(中文), 'en'(英文), 'ja'(日文)",
        ),
    ],
    translate_images: Annotated[
        bool, Option("--images/--no-images", help="是否翻译图片")
    ] = TRANSLATE_IMAGES,
    translate_toc: Annotated[
        bool, Option("--toc/--no-toc", help="是否翻译目录")
    ] = TRANSLATE_TOC,
    resume: Annotated[
        bool, Option("--resume/--no-resume", help="是否启用断点续传（从缓存恢复）")
    ] = True,
    verbose: Annotated[
        int,
        Option(
            "-v",
            "--verbose",
            count=True,
            help="提高控制台详细程度，可叠加：-v 显示工具调用、被拒原因等诊断细节",
        ),
    ] = 0,
    quiet: Annotated[
        bool, Option("-q", "--quiet", help="只输出错误，静默其他所有输出")
    ] = False,
    concurrency: Annotated[
        int,
        Option(
            "--concurrency",
            help="正文并发数：1=串行（默认，与旧行为一致）；>1 时章节/块并行翻译"
            "（上限 16），越高越快越吃供应商额度，频繁被限流时调回 1 或 2",
        ),
    ] = 1,
) -> None:
    """
    翻译 EPUB 文件

    示例：

      # 基础翻译
      epub-translator book.epub -l zh

      # 翻译图片（需要 GPT-4V）
      epub-translator book.epub -l zh --images

      # 不翻译目录
      epub-translator book.epub -l zh --no-toc

      # 不使用缓存（重新翻译）
      epub-translator book.epub -l zh --no-resume

      # 显示诊断细节 / 只输出错误
      epub-translator book.epub -l zh -v
      epub-translator book.epub -l zh -q

      # 并发翻译正文（默认串行；并发越高术语一致性越靠后波次收敛）
      epub-translator book.epub -l zh --concurrency 3
    """
    if quiet and verbose:
        print("❌ 错误：-q/--quiet 与 -v/--verbose 不能同时使用")
        raise Exit(code=1)

    # 控制台详细程度：默认 VERBOSE（进度+摘要），-v 升到 DEBUG，-q 降到 QUIET。
    # 文件日志不受影响，始终完整记录。
    level = (
        ConsoleLevel.QUIET
        if quiet
        else ConsoleLevel(min(ConsoleLevel.VERBOSE + verbose, ConsoleLevel.DEBUG))
    )
    set_console_level(level)
    if not Path(file_path).exists():
        get_logger().error(f"文件不存在 - {file_path}")
        raise Exit(code=1)

    if not file_path.endswith(".epub"):
        get_logger().error(f"不是 EPUB 文件 - {file_path}")
        raise Exit(code=1)

    # 创建翻译器
    get_logger().console("\n🚀 初始化翻译器...")
    translator = create_translator(
        target_language=target_language, cache_enabled=ENABLE_CACHE and resume
    )

    # 执行翻译
    try:
        output_file = asyncio.run(
            translator.translate_epub(
                input_file=file_path,
                target_language=target_language,
                translate_images=translate_images,
                translate_toc=translate_toc,
                resume=resume,
                concurrency=concurrency,
            )
        )

        get_logger().console("\n🎉 翻译成功完成！")
        get_logger().console(f"📁 输出文件：{output_file}")

    except KeyboardInterrupt:
        print("\n\n⚠️  用户中断翻译", file=sys.stderr)
        print("💡 提示：下次运行时使用 --resume 可以继续翻译", file=sys.stderr)

    except Exception as e:
        get_logger().error(f"翻译失败：{e}")
        import traceback

        if get_logger().console_level >= ConsoleLevel.DEBUG:
            traceback.print_exc()


@app.command()
def clear(
    file_path: Annotated[
        Optional[str],
        Argument(help="EPUB 文件路径；省略时清除全部翻译缓存"),
    ] = None,
    target_language: Annotated[
        Optional[str],
        Option("-l", "--lang", help="目标语言代码（清除指定书籍时必填）"),
    ] = None,
) -> None:
    """清除翻译缓存：指定书籍路径时清该书的缓存，省略时清空全部

    示例：

      # 清除指定书的缓存
      epub-translator clear book.epub -l zh

      # 清空全部翻译缓存
      epub-translator clear
    """
    from .cache_manager import CacheManager

    cache_manager = CacheManager()

    if file_path is None:
        count = cache_manager.clear_all()
        print(f"✓ 已清除全部翻译缓存（共 {count} 本书）")
        return

    if target_language is None:
        print("❌ 错误：指定书籍路径时必须用 -l/--lang 给出目标语言")
        raise Exit(code=1)

    cache_key = cache_manager.get_cache_key(file_path, target_language)
    cache_manager.clear_cache(cache_key)

    print(f"✓ 已清除缓存：{file_path} -> {target_language}")


def _next_build_marker(web_root: Path) -> Path:
    """判断前端是否构建过的标记：Next 生产构建必落的 BUILD_ID。"""
    return web_root / ".next" / "BUILD_ID"


def _next_bin_path(web_root: Path) -> Path:
    """next CLI 入口（用 node 直接跑它，避开 Windows 下 .bin 下的 .cmd shim）。"""
    return web_root / "node_modules" / "next" / "dist" / "bin" / "next"


def _port_open(host: str, port: int) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(0.5)
    try:
        return sock.connect_ex((host, port)) == 0
    finally:
        sock.close()


async def _wait_for_port(
    host: str,
    port: int,
    timeout: float = 30.0,
    proc: Optional[subprocess.Popen] = None,
) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            return False  # 子进程已退出，别干等满超时
        if _port_open(host, port):
            return True
        await asyncio.sleep(0.2)
    return False


async def _run_web_servers(
    *,
    host: str,
    port: int,
    api_port: int,
    no_open: bool,
    next_bin: Path,
    web_root: Path,
) -> None:
    """同进程跑 uvicorn(FastAPI) + 子进程跑 `next start`，Ctrl-C 时一起收尾。

    不走 standalone 的 server.js：Windows 下 pnpm 的符号链接让它 stat 时
    EPERM 直接崩（实测）；`next start` 直跑预构建产物无此问题，且静态资源齐全。
    """
    import uvicorn

    from .web.app import create_app

    api_app = create_app()
    server = uvicorn.Server(
        uvicorn.Config(api_app, host=host, port=api_port, log_level="warning")
    )
    api_task = asyncio.create_task(server.serve())
    next_proc: Optional[subprocess.Popen] = None
    try:
        if not await _wait_for_port(host, api_port):
            raise RuntimeError(f"后端服务未能在 {api_port} 端口启动")

        env = os.environ.copy()
        env["AUTO_EPUB_API_URL"] = f"http://{host}:{api_port}"
        next_proc = subprocess.Popen(
            [
                "node",
                str(next_bin),
                "start",
                "--hostname",
                host,
                "--port",
                str(port),
            ],
            cwd=str(web_root),
            env=env,
        )
        if not await _wait_for_port(host, port, proc=next_proc):
            raise RuntimeError(f"Web 前端未能在 {port} 端口启动")

        page_url = f"http://{host}:{port}"
        print(f"📚 Web 界面已就绪：{page_url}（API 在 {api_port} 端口，Ctrl-C 退出）")
        if api_port != 6680:
            # 两处端口都在构建期烘焙、运行时改不了：rewrites 的后端目标
            # （AUTO_EPUB_API_URL 读于 build）与 SSE 直连基址
            # （NEXT_PUBLIC_AUTO_EPUB_API_URL）。非默认端口启动时页面 REST
            # 仍指构建时后端——要么用默认 6680，要么按下面重建前端。
            print(
                f"   ⚠️  API 端口非默认 6680：前端里的后端地址在构建期已烘焙"
                f"（默认 6680），当前启动的配置下页面连不上 {api_port} 端口的后端。"
                f"请以目标端口重建前端：AUTO_EPUB_API_URL=http://{host}:{api_port} "
                f"NEXT_PUBLIC_AUTO_EPUB_API_URL=http://{host}:{api_port} pnpm --prefix web run build"
            )
        if not no_open:
            webbrowser.open(page_url)
        await api_task
    finally:
        server.should_exit = True
        if next_proc is not None and next_proc.poll() is None:
            next_proc.terminate()
            try:
                next_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                next_proc.kill()
        if not api_task.done():
            try:
                await asyncio.wait_for(api_task, timeout=10)
            except Exception:
                api_task.cancel()


@app.command()
def web(
    host: Annotated[
        str,
        Option("--host", help="监听地址（默认仅本机 127.0.0.1；无鉴权，不要改到公网）"),
    ] = "127.0.0.1",
    port: Annotated[int, Option("--port", help="Next.js 前端端口")] = 3496,
    api_port: Annotated[int, Option("--api-port", help="FastAPI 后端端口")] = 6680,
    no_open: Annotated[bool, Option("--no-open", help="不自动打开浏览器")] = False,
) -> None:
    """启动 Web 界面：Next.js 前端（3496）+ FastAPI 后端（6680）同启。

    例：
      python main.py web
      python main.py web --no-open --port 3496 --api-port 6680

    前置：uv sync --extra web；pnpm install --prefix web；
    pnpm --prefix web run build（未构建时本命令会拒绝启动并给提示）。
    开发模式：终端一 uvicorn auto_epub.web.app:create_app --factory --port 6680，
    终端二 pnpm -C web dev。
    """
    try:
        import fastapi  # noqa: F401
        import uvicorn  # noqa: F401
    except ImportError:
        print("❌ 未安装 Web 依赖，请先执行：uv sync --extra web")
        raise Exit(code=1)

    if shutil.which("node") is None:
        print("❌ 未找到 node，请先安装 Node.js >= 20（前端构建产物靠它运行）")
        raise Exit(code=1)

    web_root = Path(__file__).resolve().parent.parent / "web"
    if (
        not _next_build_marker(web_root).exists()
        or not _next_bin_path(web_root).exists()
    ):
        print("❌ 未找到前端构建产物（web/.next/BUILD_ID 或 web/node_modules/next）")
        print("   请先构建：pnpm install --prefix web && pnpm --prefix web run build")
        print(
            "   或用开发模式：uvicorn auto_epub.web.app:create_app --factory --port 6680"
        )
        print("   另开终端：pnpm -C web dev")
        raise Exit(code=1)

    try:
        asyncio.run(
            _run_web_servers(
                host=host,
                port=port,
                api_port=api_port,
                no_open=no_open,
                next_bin=_next_bin_path(web_root),
                web_root=web_root,
            )
        )
    except KeyboardInterrupt:
        print("\n已停止 Web 服务")


@app.command()
def version() -> None:
    """显示版本信息"""
    print(f"📚 EPUB Translator {__version__}")
    print("🔗 GitHub: https://github.com/leeyorke/auto-epub")


if __name__ == "__main__":
    app()
