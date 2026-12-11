"""上传落盘：流式写临时文件 → 校验 → SHA-256 → 原子改名进 library/。

落盘名一律由内容哈希决定（`library/{sha256}.epub`）：同内容重复上传天然
去重且路径稳定，这是缓存键认路径的前提（见 docs/webui-feature.md「数据布局」）。
原始文件名只保留为展示名，净化后永不参与路径拼装，防路径穿越。
"""

import hashlib
import os
import re
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path

_ILLEGAL_DISPLAY_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


@dataclass
class SavedUpload:
    sha256: str
    stored_path: Path
    display_name: str


def sanitize_display_name(filename: str) -> str:
    name = Path(filename or "").name
    name = _ILLEGAL_DISPLAY_CHARS.sub("_", name).strip().strip(".")
    return name or "book"


def _is_epub_archive(path: Path) -> bool:
    """真 EPUB 判据：ZIP 容器且包内含 mimetype 条目（只看扩展名不够）。"""
    if not zipfile.is_zipfile(path):
        return False
    try:
        with zipfile.ZipFile(path) as archive:
            return "mimetype" in archive.namelist()
    except (OSError, zipfile.BadZipFile):
        return False


async def save_upload(upload, library_dir: Path, max_bytes: int) -> SavedUpload:
    """`upload` 是 Starlette UploadFile 形态（有 filename 与 read 方法）。"""
    display_name = sanitize_display_name(getattr(upload, "filename", "") or "")
    if Path(display_name).suffix.lower() != ".epub":
        raise ValueError(f"不是 EPUB 文件：{display_name}")

    library_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = library_dir / f".tmp-{uuid.uuid4().hex}"
    digest = hashlib.sha256()
    total = 0
    try:
        with tmp_path.open("wb") as out:
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(
                        f"文件超过上限（{max_bytes // (1024 * 1024)}MB）：{display_name}"
                    )
                digest.update(chunk)
                out.write(chunk)

        if total == 0 or not _is_epub_archive(tmp_path):
            raise ValueError(f"不是有效的 EPUB 文件：{display_name}")

        sha256 = digest.hexdigest()
        stored_path = library_dir / f"{sha256}.epub"
        if stored_path.exists():
            tmp_path.unlink(missing_ok=True)  # 同内容复用既有文件
        else:
            os.replace(tmp_path, stored_path)
        return SavedUpload(
            sha256=sha256, stored_path=stored_path, display_name=display_name
        )
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def allocate_output_path(
    outputs_dir: Path, display_name: str, target_lang: str, reserved=()
) -> Path:
    """译本收口到 outputs/：`{原书名}({语言}).epub`，重名追加序号，永不覆盖。

    `reserved` 是调用方已知被占用的路径集合（同批已分配、库中已登记的）：
    文件此时可能还没被 worker 写出，只看磁盘 exists 会撞车。
    """
    outputs_dir.mkdir(parents=True, exist_ok=True)
    taken = set(reserved)
    stem = Path(display_name).stem or "book"
    candidate = outputs_dir / f"{stem}({target_lang}).epub"
    counter = 2
    while candidate.exists() or candidate in taken:
        candidate = outputs_dir / f"{stem}({target_lang}) ({counter}).epub"
        counter += 1
    return candidate
