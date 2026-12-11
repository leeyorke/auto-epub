"""供应商档案存储：`~/.auto-epub/providers.json`，原子读写。

与 `CacheManager` 同一手法（临时文件 + `os.replace`），因为同一个部署里
可能有 API 线程与 worker 同时读到它。明文落本机是刻意取舍（与既有 `.env`
同一信任级别，本地单用户前提），但**对外只给掩码**：任何 API 响应、
日志与异常都不许出现完整 Key。
"""

import json
import os
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from ..config import ModelProviderConfig, get_model_provider
from ..settings import PROVIDERS_FILE


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat()


@dataclass
class ProviderProfile:
    id: str
    name: str
    base_url: str
    api_key: str
    model: str
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def to_config(self) -> ModelProviderConfig:
        return ModelProviderConfig(
            base_url=self.base_url, api_key=self.api_key, model=self.model
        )

    def to_public(self, is_active: bool) -> dict:
        masked = f"***{self.api_key[-4:]}" if len(self.api_key) >= 4 else "***"
        return {
            "id": self.id,
            "name": self.name,
            "base_url": self.base_url,
            "model": self.model,
            "masked_key": masked,
            "has_key": bool(self.api_key),
            "is_active": is_active,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class ProviderStore:
    """档案库。`profiles[0]` 无特殊含义；默认档案由 `active_id` 显式标记。"""

    def __init__(self, path=None):
        self.path = Path(path) if path else PROVIDERS_FILE
        self._lock = threading.RLock()
        self._active_id: Optional[str] = None
        self._profiles: dict[str, ProviderProfile] = {}
        self._load()

    # ---------- 持久化 ----------

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            # 档案损坏时宁可当空库（页面可重建），不能让服务起不来。
            return
        self._active_id = data.get("active_id")
        for item in data.get("profiles", []):
            profile = ProviderProfile(
                id=item["id"],
                name=item.get("name", ""),
                base_url=item.get("base_url", ""),
                api_key=item.get("api_key", ""),
                model=item.get("model", ""),
                created_at=item.get("created_at", _now()),
                updated_at=item.get("updated_at", _now()),
            )
            self._profiles[profile.id] = profile
        if self._active_id not in self._profiles:
            self._active_id = next(iter(self._profiles), None)

    def _save_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "version": 1,
            "active_id": self._active_id,
            "profiles": [
                {
                    "id": p.id,
                    "name": p.name,
                    "base_url": p.base_url,
                    "api_key": p.api_key,
                    "model": p.model,
                    "created_at": p.created_at,
                    "updated_at": p.updated_at,
                }
                for p in self._profiles.values()
            ],
        }
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
        try:
            tmp.write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            os.replace(tmp, self.path)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise

    # ---------- 查询 ----------

    def list(self) -> List[ProviderProfile]:
        with self._lock:
            return sorted(self._profiles.values(), key=lambda p: p.created_at)

    def get(self, profile_id: str) -> Optional[ProviderProfile]:
        with self._lock:
            return self._profiles.get(profile_id)

    def get_active(self) -> Optional[ProviderProfile]:
        with self._lock:
            if self._active_id:
                return self._profiles.get(self._active_id)
            return None

    # ---------- 写入 ----------

    def _validated(
        self, name: str, base_url: str, api_key: str, model: str
    ) -> ModelProviderConfig:
        # 复用 config 的三项必填校验；报错只列缺失字段名、不回显值。
        return get_model_provider(
            ModelProviderConfig(base_url=base_url, api_key=api_key, model=model)
        )

    def create(
        self, name: str, base_url: str, api_key: str, model: str
    ) -> ProviderProfile:
        cleaned = self._validated(name, base_url, api_key, model)
        profile = ProviderProfile(
            id=uuid.uuid4().hex,
            name=(name or "").strip() or cleaned.model,
            base_url=cleaned.base_url,
            api_key=cleaned.api_key,
            model=cleaned.model,
        )
        with self._lock:
            self._profiles[profile.id] = profile
            if self._active_id is None:
                self._active_id = profile.id
            self._save_locked()
        return profile

    def update(
        self,
        profile_id: str,
        *,
        name: Optional[str] = None,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
    ) -> Optional[ProviderProfile]:
        """空 api_key 表示不换 Key；其余字段 None 表示不改。改后整档案必须合法。"""
        with self._lock:
            profile = self._profiles.get(profile_id)
            if profile is None:
                return None
            new_key = api_key.strip() if api_key else profile.api_key
            cleaned = self._validated(
                name if name is not None else profile.name,
                base_url if base_url is not None else profile.base_url,
                new_key,
                model if model is not None else profile.model,
            )
            if name is not None and name.strip():
                profile.name = name.strip()
            profile.base_url = cleaned.base_url
            profile.api_key = cleaned.api_key
            profile.model = cleaned.model
            profile.updated_at = _now()
            self._save_locked()
            return profile

    def delete(self, profile_id: str) -> bool:
        with self._lock:
            if profile_id not in self._profiles:
                return False
            del self._profiles[profile_id]
            if self._active_id == profile_id:
                self._active_id = next(iter(self._profiles), None)
            self._save_locked()
            return True

    def activate(self, profile_id: str) -> Optional[ProviderProfile]:
        with self._lock:
            profile = self._profiles.get(profile_id)
            if profile is None:
                return None
            self._active_id = profile_id
            self._save_locked()
            return profile

    def import_from_env(self) -> ProviderProfile:
        """把 `~/.auto-epub/.env` 现行配置导入为一个档案并设为默认。

        只读 .env、永不回写它（CLI 继续用 .env，两边并存）。已有同
        (base_url, model) 档案时直接激活它，不建重复档案。
        """
        config = get_model_provider()  # .env 不完整时抛 ValueError 由上层转 400
        with self._lock:
            for profile in self._profiles.values():
                if (
                    profile.base_url == config.base_url
                    and profile.model == config.model
                ):
                    self._active_id = profile.id
                    self._save_locked()
                    return profile
        profile = self.create(
            "默认供应商（.env）", config.base_url, config.api_key, config.model
        )
        self.activate(profile.id)
        return profile


async def test_connection(profile: ProviderProfile) -> dict:
    """向 `{base_url}/models` 发一次 GET 探活，区分三类失败。

    只回 ok/error_kind/status，绝不回供应商原始响应体（可能含 Key 回显），
    也不把异常字符串（可能带 URL 里的 Key 片段）透传出去。
    """
    import httpx

    url = profile.base_url.rstrip("/") + "/models"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                url, headers={"Authorization": f"Bearer {profile.api_key}"}
            )
    except Exception:
        return {"ok": False, "error_kind": "unreachable", "status": None}
    if resp.status_code == 200:
        return {"ok": True, "error_kind": None, "status": 200}
    if resp.status_code in (401, 403):
        return {"ok": False, "error_kind": "auth", "status": resp.status_code}
    return {"ok": False, "error_kind": "unsupported", "status": resp.status_code}
