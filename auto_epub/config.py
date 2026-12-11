import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv


@dataclass
class ModelProviderConfig:
    """一个 OpenAI 兼容供应商的连接配置（三项全必填）。

    历史名 `_ModelProvider` 保留为别名：早期代码与测试按此名导入。
    """

    base_url: str
    api_key: str
    model: str


_ModelProvider = ModelProviderConfig


def _load_env() -> tuple[str, str, str]:
    env_path = Path.home() / ".auto-epub/.env"
    if env_path.exists():
        load_dotenv(dotenv_path=env_path, override=True)
    api_base_url = os.getenv("API_BASE_URL", "")
    api_key = os.getenv("API_KEY", "")
    api_model = os.getenv("API_MODEL", "")
    return api_base_url, api_key, api_model


def _validate_provider(
    provider: ModelProviderConfig, source: str
) -> ModelProviderConfig:
    """三项全非空校验。报错只列缺失字段名，绝不回显任何字段值（尤其 api_key）。

    旧实现是「三者任一非空就放行」，空字段会一路传到模型构造/供应商才以难懂的
    报错爆出来；Web 档案与 .env 共用同一道校验，缺哪项在入口处一次说清。
    """
    cleaned = ModelProviderConfig(
        base_url=(provider.base_url or "").strip(),
        api_key=(provider.api_key or "").strip(),
        model=(provider.model or "").strip(),
    )
    missing = [
        name
        for name, value in (
            ("base_url", cleaned.base_url),
            ("api_key", cleaned.api_key),
            ("model", cleaned.model),
        )
        if not value
    ]
    if missing:
        raise ValueError(
            f"model provider not fully configured in {source}: "
            f"missing {', '.join(missing)}"
        )
    return cleaned


def get_model_provider(
    override: Optional[ModelProviderConfig] = None,
) -> ModelProviderConfig:
    """拿到生效的供应商配置。

    `override` 非空时直接校验并返回它（Web 任务按档案注入走这条，不碰 .env）；
    为 None 时维持 CLI 历史行为：读 `~/.auto-epub/.env`。
    """
    if override is not None:
        return _validate_provider(override, "override")

    api_base_url, api_key, api_model = _load_env()
    provider = ModelProviderConfig(
        base_url=api_base_url, api_key=api_key, model=api_model
    )
    if not any([api_base_url, api_key, api_model]):
        raise ValueError("API provider not configured in ~/.auto-epub/.env")
    return _validate_provider(provider, "~/.auto-epub/.env")


if __name__ == "__main__":
    print(get_model_provider())
