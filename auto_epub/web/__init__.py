"""WebUI 后端包（FastAPI）：供应商档案、批量任务队列、上传与进度推送。

设计与约束见 docs/webui-feature.md；分层结论（单 worker 串行等）落地后同步写入
docs/ARCHITECTURE.md。翻译引擎本体仍在 auto_epub.translator / chunk_translator，
本包只是它外面的一层服务与状态管理，不复制任何翻译逻辑。
"""

from .app import create_app

__all__ = ["create_app"]
