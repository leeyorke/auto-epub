"""Web API 请求/响应模型。

字段命名与前端 `web/src/lib/types.ts` 一一对应，两边改动必须同步合入。
本文件同时是「事件 payload 形状」的权威定义处；引擎侧发射的事件
（`ProgressEvent`）只到 type+payload 为止，seq/ts 由任务库附加。
"""

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class ProviderCreate(BaseModel):
    name: str
    base_url: str
    api_key: str
    model: str


class ProviderUpdate(BaseModel):
    """api_key 留空/缺省 = 保持原 Key 不动（前端「不换 Key」就发空）。"""

    name: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    model: Optional[str] = None


class ProviderPublic(BaseModel):
    """对外视图：只有掩码，没有完整 Key（任何响应都不许出现 Key 明文）。"""

    id: str
    name: str
    base_url: str
    model: str
    masked_key: str
    has_key: bool
    is_active: bool
    created_at: str
    updated_at: str


class ProviderTestResult(BaseModel):
    ok: bool
    error_kind: Optional[str] = None  # auth | unsupported | unreachable | config
    status: Optional[int] = None


class JobPublic(BaseModel):
    id: str
    batch_id: str
    display_name: str
    target_lang: str
    provider_id: Optional[str] = None
    provider_name: Optional[str] = None
    provider_model: Optional[str] = None
    status: str
    completed_chapters: int = 0
    total_chapters: int = 0
    completed_chunks: int = 0
    total_chunks: int = 0
    concurrency: int = 1
    failed_chapters: List[str] = Field(default_factory=list)
    current_stage: Optional[str] = None
    current_chapter: Optional[int] = None
    current_title: Optional[str] = None
    current_chunk: Optional[int] = None
    current_total_chunks: Optional[int] = None
    error: Optional[str] = None
    output_file: Optional[str] = None  # 仅文件名（附件名），不暴露服务器路径
    has_output: bool = False
    created_at: str
    started_at: Optional[str] = None
    finished_at: Optional[str] = None


class BatchPublic(BaseModel):
    id: str
    created_at: str
    target_lang: str
    provider_id: Optional[str] = None
    provider_name: Optional[str] = None
    provider_model: Optional[str] = None
    concurrency: int = 1
    jobs: List[JobPublic] = Field(default_factory=list)


class JobEventPublic(BaseModel):
    seq: int
    job_id: str
    type: str
    ts: str
    payload: Dict[str, Any] = Field(default_factory=dict)


class EventHistoryPublic(BaseModel):
    """事件历史增量轮询响应（`GET /api/jobs/{id}/events/history`）。"""

    events: List[JobEventPublic] = Field(default_factory=list)


class LogTailPublic(BaseModel):
    lines: List[str] = Field(default_factory=list)
    log_file: Optional[str] = None  # 仅文件名，防路径外泄


class ClearCacheResult(BaseModel):
    ok: bool
    cache_key: str
