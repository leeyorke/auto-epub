# Web 页面方案：用 Next.js 为 EPUB 翻译工具做 WebUI

> 状态：**已实现（P0–P3）**，默认端口 Next **3496** / API **6680**。
> 启动：`uv sync --extra web` → `pnpm install --prefix web && pnpm --prefix web run build` → `python main.py web`。
>
> 适用范围：**本地单用户**，服务只监听回环地址（127.0.0.1）。
> 架构不变量与红线出处统一索引在 [`docs/ARCHITECTURE.md`](./ARCHITECTURE.md)，本文档只引用、不复述证据段；
> 落地结论（单 worker 串行等）已回写该文件「WebUI」一节。
>
> 实现相对本方案的已知偏差（以代码为准）：
> 1. 上传校验不过的批次采取**整批拒绝**（400），不做逐本部分成功；已落盘的去重文件保留在 `library/`。
> 2. 开发模式启动 FastAPI 用工厂模式：`uv run uvicorn auto_epub.web.app:create_app --factory --port 6680`
>    （模块级不预建 app，避免 import 即触碰真实 `~/.auto-epub` 数据目录）。
> 3. 取消实现依赖引擎侧 `asyncio.CancelledError` 穿透块循环/目录/图片阶段的修复（见 P0 改造）。
> 4. 生产启动子进程用 `next start` 跑预构建产物，不用 standalone 的 `server.js`：
>    Windows 上 pnpm 符号链接会让 standalone 启动时 `stat` 报 EPERM（实测崩溃）。

## 目录

- [目标](#目标)
- [现状与约束](#现状与约束)
- [红线对 Web 的映射](#红线对-web-的映射)
- [总体架构](#总体架构)
- [Python 后端改造](#python-后端改造)
- [API 契约](#api-契约)
- [进度事件模型](#进度事件模型)
- [Next.js 前端](#nextjs-前端)
- [数据布局](#数据布局)
- [任务队列与状态机](#任务队列与状态机)
- [安全与隐私](#安全与隐私)
- [失败模式与边界](#失败模式与边界)
- [测试与验收](#测试与验收)
- [分阶段落地](#分阶段落地)
- [保持不变的承诺](#保持不变的承诺)

## 目标

给现有的 EPUB 多语言翻译工具补一个浏览器页面，让用户不用敲命令行也能：

1. **翻译书籍**：上传一本或多本 EPUB，选择目标语言，点「开始翻译」。
2. **查看进度**：实时看到每本书翻到第几章、当前章第几块、每块每次尝试的结果；
   失败章节、部分完成状态必须如实显示（与 CLI「已生成的文件中，未完成章节仍是原文」的口径一致）。
3. **批量翻译**：一次提交多本书，排队顺序执行，一本失败不阻塞其余；可取消任意一本，取消后续译只补未校验的块。
4. **配置模型供应商**：在页面里维护多套 OpenAI 兼容供应商（`base_url` / `api_key` / `model`），
   可设默认、可逐批指定、可测试连通性，现有 `~/.auto-epub/.env` 配置可一键导入。

### 非目标（v1 不做）

- 多用户、登录鉴权、局域网/公网部署（见「安全与隐私」：无鉴权只允许本机使用）。
- 多本书并行翻译（串行队列的原因见「任务队列与状态机」；并行需要先重构日志单例，列入后续阶段）。
- 暂停/断点标记为「已暂停」状态（取消 + 续译即是现成的暂停语义）。
- 在页面里预览/编辑书稿正文或译文 HTML。
- 在页面里修改块大小、输出上限、重试次数等预算类参数（理由见红线 10 的映射）。
- 定时任务、队列优先级、用户间共享书库。

## 现状与约束

方案的地基是现有代码，以下结论均以代码为准（路径为仓库相对路径）：

- **翻译引擎是纯 Python，不可搬家。** 章节循环、递归切分、块级循环、标签校验、重试全部由
  `auto_epub/translator.py`（编排器 `EpubTranslator`）与 `auto_epub/chunk_translator.py`
  （块级翻译）控制；章节正文是"一块原文进、一块译文出"的无工具调用，目录/图片才用带工具的
  Agent。把这套逻辑用 TypeScript 重写一遍，等于把 `docs/ARCHITECTURE.md` 里每条红线的证据
  重新踩一遍——否决。Next.js 只能做前端，翻译必须继续跑在现有 Python 代码上。
- **现有入口只有 CLI 与编程式 API。** `auto_epub/cli.py`（Typer：`translate`/`clear`/`version`）
  和 `auto_epub/client.py` 的 `create_translator(target_language, cache_enabled)` →
  `EpubTranslator.translate_epub(input_file, target_language, translate_images, translate_toc, resume, console_level)`
  （返回输出文件路径）。`example.py` 里已有"顺序翻多本、单本失败继续下一本"的现成模式可抄。
- **供应商目前是全局单例配置。** `auto_epub/config.py` 的 `get_model_provider()` 每次从
  `~/.auto-epub/.env` 读 `API_BASE_URL`/`API_KEY`/`API_MODEL`，`client._build_model()` 据此
  统一构造两个 Agent——两者必须共享同一套 token 预算，否则块级译文会被静默截断。
  注意现有校验是 `if not any([...])`：三项中只要有一项非空就放行，空字段会一路传到供应商才报错。
- **进度与续传的权威来源是缓存文件，不是任务系统。**
  `TranslationProgress`（`auto_epub/models.py`：`completed_chapters`/`total_chapters`/
  `failed_chapters`/`glossary`/`toc_titles` 等）经 `CacheManager` 加锁 + 原子写入
  `~/.auto-epub/cache/`；块级进度在 `chunks/{章节哈希}/{块原文哈希}.html`，
  **文件存在即块已通过校验**。缓存键是 `md5(文件绝对路径 + 目标语言)`——
  上传文件如果每次落到随机临时路径，绝对路径一变，缓存键就变，断点续传永远命中不了。
  这是存储设计（见「数据布局」）的第一约束。
- **输出路径目前写死规则。** `EpubTranslator._generate_output_path()` 把结果写到源文件同目录的
  `{书名}({语言}).epub`，没有参数可覆盖。Web 场景需要把结果落到统一的输出目录，
  因此需要一个向后兼容的可选参数（见后端改造）。
- **日志是模块级单例。** `auto_epub/logger.py` 的 `get_logger()`/`init_logger()` 是全局单例，
  `init_logger` 在每本书开翻时覆盖全局状态；`chunk_result` 已经产出结构化 payload
  （章/块/尝试次/标签比/结束原因），文件日志始终完整落盘在 `~/.auto-epub/logs/`。
  结论：v1 里一本书的翻译必须在同一进程内整体串行，任务之间不共享日志状态；
  同时这也说明不能拿日志文件当 Web 进度源——多任务时日志无法对应到具体任务。
- **并发工具存在但未接入主流程。** `auto_epub/concurrent_manager.py` 提供信号量/限速，
  当前翻译是串行的。它是为"任务列表并发执行"设计的，与持久队列不是一个东西，
  v1 的 worker 不直接复用它（后续如做并行再评估）。

## 红线对 Web 的映射

`docs/ARCHITECTURE.md`「关键设计决策与不变量」是硬约束，Web 层每条都不许绕：

| 红线（索引） | 对 Web 方案的要求 |
|------|------------------|
| 1. 切分只能由 Python 做 | 浏览器与 API 层永不切分章节；切分仍在 `prepare_chapter`，每章只切一次 |
| 2. 分块发放非破坏性、按块号定位 | Web 重试 = 重新提交一个 `resume=True` 的任务，靠块缓存只补坏块；禁止在 API 层删块缓存来"强制重译"（强制重译入口是 `clear-cache`，见 API） |
| 3. 单请求输入与块序号无关 | 每本书开翻时用钉住的供应商配置一次性构建两个 Agent，块循环中途不换模型、不换参数 |
| 4. 目录/图片工具调用必须串行 | `_run_agent` 的 `sequential_tool_calls()` 原样保留；单 worker 串行执行进一步保证任务间不并发触发工具写进度 |
| 5. 进度文件原子写入、读-改-写走 `update_progress` | API 层绝不直接写缓存 JSON；任务库（SQLite）是另一份独立状态，与翻译进度文件不混写；清缓存只能走 `CacheManager` |
| 6. 不完整章节不标记完成；只有通过校验的块才进块缓存 | 任务的"完成"口径从 `TranslationProgress` 派生：`completed < total` 时任务是 `completed_with_failures`，下载按钮带警告；取消发生在某块请求中途时，该章不算完成、坏块不进缓存 |
| 7. 只用块级标签判定漏译、不做标签配平 | Web 不发明第二套完整性指标；失败章节的判据与 CLI 完全一致（`finalize_chapter` 返回值） |
| 8. 块级与章级重试不相乘、`chunk_attempts` 不重置 | 不动 `EpubContext` 的记账方式；API 的"续译"新建任务后 `chunk_attempts` 从零开始——与 CLI 每次新进程跑 `--resume` 的语义一致，因为已通过的块只读块缓存、不会被重发 |
| 9. 每块每次尝试留一行日志 | 进度事件必须与 `chunk_result` 同点发出：包括命中缓存、原样透传、额度耗尽这次不发请求三种分支，每次尝试一行事件、一行文件日志，两份都要留 |
| 10. `INPUT_MAX_TOKENS` 必须显著小于 `OUTPUT_MAX_TOKENS` | 预算类常量不进 UI、仍只在 `auto_epub/settings.py`；将来若要开放，必须校验不等式关系而不是自由填表 |

## 总体架构

否决的备选方案先说清楚：

- **Next.js Route Handler 直接拉起 CLI/Python 子进程跑翻译**：进程间只能靠解析 stdout 文本
  推导进度，任务隔离、取消（Windows 下杀进程树）、多供应商传参都别扭——否决。
- **翻译逻辑用 TypeScript 在 Node 侧重写一版**：分块器、接力包、校验器、缓存格式全部要复刻，
  红线覆盖全丢——否决。
- **Redis/Celery 式任务队列**：本地单用户单进程场景下纯属过重——否决。

采用两段式：**Next.js（App Router + TypeScript）只做前端，现有 Python 引擎外面包一层
FastAPI 作为唯一后端**，Next 用 `rewrites` 把 `/api/*` 同源转发到后端，浏览器看不到跨域、
后端端口不对浏览器直接暴露更多表面积。

```mermaid
flowchart LR
    Browser["浏览器<br/>Next.js 页面 :3496"]
    Next["Next.js<br/>App Router + TS<br/>页面 / 组件 / SSE 客户端"]
    Rewrite["next.config rewrites<br/>/api/* 同源转发"]
    FastAPI["FastAPI 后端 :6680 (127.0.0.1)<br/>auto_epub/web/app.py"]
    Providers["ProviderStore<br/>~/.auto-epub/providers.json"]
    JobStore[("JobStore (SQLite)<br/>~/.auto-epub/web/jobs.db")]
    Library["library/{sha256}.epub<br/>outputs/{书名}(lang).epub"]
    Worker["单 worker 队列<br/>auto_epub/web/worker.py"]
    Engine["现有翻译引擎<br/>EpubTranslator + chunk_agent"]

    Browser --> Next
    Next -->|"fetch + EventSource"| Rewrite
    Rewrite --> FastAPI
    FastAPI --> Providers
    FastAPI --> JobStore
    FastAPI --> Library
    FastAPI -->|"入队 book_job"| Worker
    Worker -->|"create_translator(provider=…) → translate_epub("| Engine
    Engine -. "progress_callback 事件" .-> Worker
    Worker -. "事件落库 + SSE 推送" .-> JobStore
    Engine -->|"沿用现有 CacheManager"| Cache["~/.auto-epub/cache/"]
```

要点：

- **供应商配置只活在后端。** 浏览器表单提交的 `api_key` 只进后端落盘，前端任何响应都拿不到
  完整 Key（只回掩码）；Next.js 服务端同样不持有 Key。
- **浏览器上传直达 FastAPI**（FormData 经 rewrites 转发），不在 Node 侧中转缓冲，
  避免大文件（整本 EPUB 可达数十 MB）在 Node 内存里过一遍。
- **一台机器、两个进程、一条命令拉起**（见 `web` 命令）；开发期两进程分开跑、热更新互不影响。

## Python 后端改造

全部是**向后兼容的加参数**：不填新参数时，CLI 与编程式API 的行为逐字节不变。
原则：不动块循环、校验、缓存的任何既有逻辑，只在边缘开注入点与观测点。

### 1. 供应商可注入（`auto_epub/config.py`、`auto_epub/client.py`）

- `config.py`：把 `_ModelProvider` 提升为公开的不可变配置对象（仍是 `base_url`/`api_key`/`model`
  三字段）；`get_model_provider(override=None)` 在「override 非空」时直接返回它，
  否则维持读 `~/.auto-epub/.env` 的现有行为；校验从"三者任一非空"改为"三者全非空"，
  报错时列出缺失的字段名，**绝不能把 Key 写进异常消息或日志**。
- `client.py`：`_build_model(provider=None)`、`create_epub_agent(语言, provider=None)`、
  `create_chunk_agent(语言, provider=None)`、`create_translator(语言, cache_enabled, provider=None)`
  逐层透传；`provider=None` 回落到 `get_model_provider()`。两个 Agent 必须用同一个 provider
  构建（保持现有"两边预算一致"的约束），禁止一块一供应商。

### 2. 进度回调与输出路径参数（`auto_epub/translator.py`、`auto_epub/chunk_translator.py`）

- `EpubTranslator.translate_epub(...)` 新增两个可选参数：
  - `output_file: str | None = None`：给了就用它做最终写盘路径，不给则维持
    `_generate_output_path()` 的同目录规则（CLI 行为不变）。
  - `progress_callback`：见下一节「进度事件模型」的接法。它必须在**日志单例之外**工作——
    回调是显式参数传递，不依赖 `get_logger()` 的全局状态，这样将来做并行时不用推翻接口。
- 事件发射点（与现有日志点一一对应，不新发明口径）：
  - `translate_epub` 开头：任务级事件（总章数、源语言）；
  - 章循环每次 `_translate_chapter_with_retry` 前：章节开始（含待翻序号 `position/total`）；
  - `translate_one_chunk` 内、与 `logger.chunk_result` **同一时机**：每次尝试一行块事件——
    包含供应商侧异常被计入尝试、返回原文透传（`passthrough`）、命中块缓存（`cached`）、
    以及"块级额度已用尽、本次不发请求"这个什么都没干的分支（红线 9）；
  - `finalize_chapter` 返回后：章节完成/判定不完整（含原因、通过块数/总块数）；
  - 目录阶段、图片阶段各一次独立 run 前后：阶段切换事件；
  - `_finalize_and_report`：任务收尾事件（完成章数、总章数、失败章节清单、输出路径）。
- 回调签名与线程：回调可能运行在翻译协程里；实现上要求它是非阻塞的纯转发
  （后端 worker 用 `call_soon_threadsafe` 投递进 asyncio 队列再落库+广播），
  翻译侧不得在回调里做 IO；回调抛异常必须被吞掉并记一行日志，**观测通道绝不允许拖死翻译本身**
  （与 `logger` 里"写日志失败不影响翻译"的取舍一致）。

### 3. 新增 `auto_epub/web/` 包

| 文件 | 职责 |
|------|------|
| `app.py` | FastAPI 工厂 `create_app(...)`：CORS 不开（同源转发）、路由挂载、启动时做任务库恢复；`uvicorn auto_epub.web.app:create_app --factory` 可直接拉起 |
| `providers.py` | 供应商档案存储：`~/.auto-epub/providers.json` 的原子读写（tmp 文件 + `os.replace`，照抄缓存的写法）、掩码输出、连通性测试 |
| `store.py` | SQLite 任务库：批次/书籍任务/事件三表，全部状态迁移在此；启动恢复（running→interrupted） |
| `worker.py` | 单 worker 消费队列：一本书一个 `translate_epub` 调用；取消信号、状态落库、事件落库并广播给 SSE 订阅者 |
| `schemas.py` | Pydantic 请求/响应模型（同时是给前端 `types.ts` 对照抄写的契约来源） |
| `uploads.py` | 上传落盘：流式写临时文件 → 校验 → SHA-256 → 原子改名到 `library/` |

### 4. 启动命令（`auto_epub/cli.py` 新增 `web` 子命令）

```bash
python main.py web [--host 127.0.0.1] [--port 3496] [--api-port 6680] [--no-open]
```

- 生产模式：先起 uvicorn（FastAPI），等 `/api/health` 通了再拉起 Next standalone 服务进程，
  最后开浏览器；Ctrl-C 时两个子进程一起收尾。`web/` 没构建过、或没装 `web` extra 时，
  命令直接报错并打印正确的安装/构建命令，不要半拉起后留孤儿进程。
- 依赖装法：`pyproject.toml` 新增 optional extra
  `web = ["fastapi", "uvicorn", "python-multipart"]`，`uv sync --extra web` 安装并
  `uv lock` 更新锁文件；纯 CLI 用户的默认安装体积与行为不变。
- 开发模式（写进 README）：终端一 `uv run uvicorn auto_epub.web.app:create_app --factory --port 6680 --reload`，
  终端二 `pnpm -C web dev`。Next 的 rewrites 从环境变量读后端地址
  （默认 `http://127.0.0.1:6680`），两边都支持改端口。

## API 契约

所有路径前缀 `/api`，响应为 JSON（下载与 SSE 除外）。错误统一返回
`{"detail": "..."}`，状态码沿 HTTP 语义；实现时以 FastAPI 自动生成的 OpenAPI
（`/docs`，仅本机使用）为准回头核对本表。

### 供应商

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/providers` | 档案列表：`{id, name, base_url, model, masked_key, has_key, is_active, created_at, updated_at}`，永不含完整 Key |
| POST | `/api/providers` | 新建档案：`{name, base_url, api_key, model}`；三项必填、Key 非空 |
| GET | `/api/providers/{id}` | 单档案（同样掩码） |
| PATCH | `/api/providers/{id}` | 改名/改地址/改模型；`api_key` 留空或缺省 = 保持原 Key 不动 |
| DELETE | `/api/providers/{id}` | 删除；若被 queued/running 的任务引用返回 **409**（已完成任务只保存快照元信息，不引用档案本体） |
| POST | `/api/providers/{id}/activate` | 设为默认档案；只影响之后新建批次，不改已入队任务钉住的供应商 |
| POST | `/api/providers/{id}/test` | 连通性测试：后端请求 `{base_url}/models`（10 秒超时），返回 `{ok, error_kind?}`；区分「鉴权失败」「端点不支持 `/models`」「网络不可达」三类，不要把供应商原始响应体（可能含 Key 回显）透传给前端 |

首次启动且 `providers.json` 不存在、而 `~/.auto-epub/.env` 有完整配置时，
前端设置页提供「导入现有 .env 为默认档案」按钮（后端执行一次导入并落盘），
导入后 `.env` 保持原样不动（CLI 继续可用）。

### 批次与书籍任务

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/batches` | multipart：多文件 `files[]` + `target_lang` + `provider_id`（缺省用默认档案）+ `translate_toc`/`translate_images`/`resume`（与 CLI 同名同义，缺省值同 `settings.py`）。返回批次与各书任务，状态 `queued`。同一「内容哈希 + 目标语言」已有 queued/running 任务时整批返回 **409** 并指出冲突书目 |
| GET | `/api/batches` | 批次列表（时间倒序），含每批内各书任务的状态与进度摘要 |
| GET | `/api/batches/{id}` | 单批次详情：逐书任务、各自进度、阶段、失败章节 |
| GET | `/api/jobs/{id}` | 单书任务详情；进度以持久化 `TranslationProgress` 为准实时派生 |
| POST | `/api/jobs/{id}/cancel` | 请求取消：running 的标记 `cancelling` 并取消其协程；queued 的直接置 `cancelled` 出队；已终态的重复调用返回当前状态（幂等） |
| POST | `/api/jobs/{id}/retry` | 终态任务（`failed`/`cancelled`/`interrupted`/`completed_with_failures`）续译：新起一次执行（`resume=True` 固定打开，靠块缓存只补坏块），不复制文件、不清缓存 |
| POST | `/api/jobs/{id}/clear-cache` | 对应 CLI `clear 书 -l 语言`：仅非 running 时允许，二次确认在前端做；实现走 `CacheManager` 对该任务的 `cache_key` 执行，不接受客户端传任意路径 |
| GET | `/api/jobs/{id}/download` | 下载译出 EPUB（附件名 `{原书名}({语言}).epub`）；`completed_with_failures` 时仍可下载，前端必须同时展示警告。路径只从库内记录读，客户端不能指定 |
| GET | `/api/jobs/{id}/events` | SSE 事件流（见下节），支持 `?after={seq}` 断线补发与 `Last-Event-ID` |
| GET | `/api/jobs/{id}/log?tail={n}` | 该书本次诊断日志尾部 `n` 行（纯文本，前端转义展示）；行数设上限（如 500），防大日志拖垮页面 |

上传校验（`uploads.py`）：扩展名须为 `.epub`（大小写不敏感）→ 流式写临时文件边写边算
SHA-256 → 校验 ZIP 魔数且包内含 `mimetype` 条目（EPUB 判据）→ 单文件上限默认 200MB
（配置项放后端常量，**不进设置页表单**）→ 校验通过才原子改名进 `library/{sha256}.epub`。
同 SHA 内容重复上传判为同一本书，复用已有路径（任务之间靠内容哈希认书，
与缓存键认路径是两个层次：前者去重文件，后者靠稳定路径命中缓存）。

### SSE 契约

- `Content-Type: text/event-stream`，事件名 = 事件 `type`，`data` 为单行 JSON，含 `seq`。
- 连接建立后先补发 `after` 之后的历史事件，再实时推送；作业进入终态后服务器推送一条
  `job_done`/`job_failed`/`job_cancelled` 终态事件并关闭流。
- 无事件时每 15 秒发一条注释行心跳，防代理/浏览器掐连接；前端断开只影响看进度，
  任务在后端照常执行（关浏览器 ≠ 停翻译，页面上须明确告知）。
- 前端策略：EventSource 为主通道；连接失败或组件重挂时退回 3 秒轮询 `GET /api/jobs/{id}`
  兜底展示，拿到 SSE 后再切回实时模式。

## 进度事件模型

事件结构（落库与推送共用同一份）：

```jsonc
{
  "seq": 42,                 // 任务内单调递增序号，落库唯一
  "job_id": "…",
  "type": "chunk_attempt",   // 见下表
  "ts": "2026-09-01T12:00:00+08:00",
  "payload": { /* 按 type */ }
}
```

| type | payload | 来源 |
|------|---------|------|
| `job_started` | `{total_chapters, source_lang, target_lang, pending_chapters}` | `translate_epub` 建立进度后 |
| `chapter_started` | `{index, title, position, pending_total}` | 章循环每章入口（位置从 1 计，与 CLI `[pos/total]` 一致） |
| `chunk_attempt` | `{chapter, chunk, total_chunks, attempt, ok, cached, passthrough, reason?, finish_reason?, usage?}` | 与 `logger.chunk_result` 同点；失败分支（含额度耗尽不发请求）的 `ok=false` 同样发 |
| `chapter_done` | `{index, ok, reason, passed_chunks, total_chunks}` | `finalize_chapter` 返回值原样 |
| `stage_started` | `{stage: "toc" \| "images"}` | 目录/图片独立 run 之前 |
| `job_done` | `{completed, total, failed_chapters[], output_file}` | `_finalize_and_report` 之后；`failed_chapters` 名单以进度文件为准 |
| `job_failed` | `{error_type, message}` | 未捕获异常（文件损坏、供应商未配置、模型构造失败等） |
| `job_cancelled` | `{}` | worker 捕获取消后 |

前端展示口径（写死，不自由发挥）：

- **总进度** = `completed_chapters / total_chapters`（读翻译进度文件派生，重启后不回退）；
  仅存在 chapter/chunk 粒度事件时以内存计数近似，页面标注"实时估算"。
- **当前工作** = 最近的 `chapter_started` + 最近的 `chunk_attempt`（如「第 12 章 · 块 5/23 · 第 2 次尝试」）。
- **ETA** 只按已完成章节的速率粗估（已完成章数/已用时），单章内不做块级 ETA；
  长章节一块可能耗时数分钟，粗估会跳，属已知粗糙度，页面文案须标注「预计」。
- 失败章节清单、部分完成警告、词条计数等一律从事件/进度派生，禁止前端另建一套判定。

## Next.js 前端

技术基线：Node ≥ 20、Next.js App Router + React + TypeScript（`strict`）、pnpm 锁版本
（`packageManager` 字段钉住）。样式方案不在本文档钉死组件库——只要求无重型 UI 框架、
不引入图标/动图等无关资产；组件再小也要保证状态可读（状态徽章 + 进度条 + 阶段文案三件套齐全）。

仓库布局：`web/` 与现有 Python 根目录并列（不进 `auto_epub/` 包内），
`web/package.json`、`web/next.config.ts`（rewrites 读 `AUTO_EPUB_API_URL` 环境变量，
缺省 `http://127.0.0.1:6680`）、`web/src/` 放应用代码。

路由（App Router）：

| 路由 | 页面 | 内容 |
|------|------|------|
| `/` | 任务列表 | 批次/任务表：书名、目标语言、供应商、状态、章节进度条、操作（查看/取消/续译/下载）；运行中任务置顶呼吸提示；从本页发起"新建翻译" |
| `/batches/new` | 新建批量任务 | 多文件拖拽+点击上传（选后先展示待传清单与各自校验状态）、目标语言（常用语言下拉 + 自定义文本框，与 CLI 自由字符串语义一致）、供应商下拉（默认档案预选）、开关：翻译目录（默认开）、翻译图片（默认关）、断点续传（默认开）；提交前汇总将执行的任务数与冲突检查（409 时逐本指出） |
| `/batches/[id]` | 批次详情 | 批次总进度（按书加权仅作展示）；逐书卡片：阶段、当前章/块、总进度条、失败章节、耗时；SSE 实时事件尾巴 + 日志尾巴两个面板；取消/续译/下载/清缓存按钮（按状态机可用性置灰）。关页面不影响后端执行，页面须有提示文案 |
| `/settings/providers` | 供应商设置 | 档案列表（掩码 Key、默认标识）、新建/编辑表单（Key 输入框留空=不换）、设为默认、删除、连通性测试按钮及三类失败提示；空列表时引导「导入现有 .env」或「新建档案」；保存成功后提示"将从下一次新建任务起生效，已排队任务不变" |

代码组织口径：

- `src/lib/types.ts`：与后端 `schemas.py` 一一对应的 TS 类型（手写对照，不做代码生成）；
  字段改动必须两边同步合入。
- `src/lib/api.ts`：唯一 fetch 入口（错误统一成 `{detail}` 提示、路径拼装收口一处）。
- `src/lib/useJobEvents.ts`：SSE 订阅 Hook（`after` 续传、断线切轮询、组件卸载关流）。
- 服务端组件仅用于首屏拉取列表等只读数据；所有写操作走客户端调用 FastAPI，
  Next 服务端不承载任何业务状态、不碰文件系统里的书籍与缓存。

## 数据布局

```
~/.auto-epub/
├── .env                     # 既有：CLI 默认配置（导入档案后仍保留，互不覆盖）
├── providers.json           # 新增：供应商档案（含 api_key，明文落本机，见安全节）
├── cache/                   # 既有：翻译进度/章节/块缓存（结构与缓存键不变）
├── logs/                    # 既有：诊断日志（不变）
└── web/
    ├── jobs.db              # 新增：SQLite 任务库（批次/任务/事件）
    ├── library/
    │   └── {sha256}.epub    # 上传原件，按内容哈希沉淀（稳定路径 → 缓存键稳定）
    └── outputs/
        └── {原书名}({语言}).epub   # 译本（重名追加序号后缀，永不覆盖已有文件）
```

- `providers.json` 结构：`{version, active_id, profiles: [{id, name, base_url, api_key, model, created_at, updated_at}]}`；
  每次写走临时文件 + `os.replace`（与 `CacheManager._save_locked` 同一手法），不接受并发写坏。
- `jobs.db` 三表要点：`batches(id, created_at, target_lang, provider_id, options...)`、
  `book_jobs(id, batch_id, sha256, display_name, stored_path, output_path, status, provider_snapshot(base_url, model, name), error, created_at, started_at, finished_at)`、
  `events(job_id, seq, type, ts, payload_json, PK(job_id, seq))`。
  任务行**不存 api_key**：运行时按 `provider_id` 从档案库现取；档案被删时仅允许在无 queued/running
  引用后删除（见 API 的 409），已完成任务靠快照里的 `base_url/model/名称` 展示历史即可。
- 书的"身份"分三层不要混：内容哈希认文件（去重上传）、稳定绝对路径认缓存键
  （命中块缓存）、`book_jobs.id` 认一次执行（任务与事件）。换供应商/换语言不改变缓存键的路径部分，
  只改变语言部分 —— 换供应商续译能复用已校验块，换语言则是新缓存命名空间，这与 CLI 行为一致。

## 任务队列与状态机

状态：`queued → running → (completed | completed_with_failures | failed) | cancelling → cancelled`，
另有重启恢复态 `interrupted`。规则：

- **单 worker、FIFO、全局串行**（`WEB_CONCURRENCY` v1 写死为 1）：原因是日志模块单例 +
  每任务新建 `CacheManager` 实例对同一缓存键的并发写风险。即便不同书路径不同、
  缓存键不同，并行也会互相覆盖全局日志器状态。并行化前置条件是把日志器改成实例/上下文传递，
  列入后续阶段单独评审，不在本方案顺手做。
- 同批多书按提交顺序排队；**一本书 `job_failed`/`completed_with_failures` 不阻塞同批后续书**
  （`worker` 对每本独立 try/except，抄 `example_batch_translation` 的骨架）。
- 取消语义：`cancel` 对 running 任务置 `cancelling` 并 `task.cancel()` 当前协程；
  worker 捕获 `CancelledError` 后置 `cancelled` 并结束该书。正在进行的 HTTP 请求会被取消，
  已通过校验的块早已进块缓存、未完成章不落入 `completed_chapters`（现有不变量兜底），
  章节级同步写盘段（`finalize_*`）极短，接受其不可打断。
- 防重复：同一「sha256 + target_lang」同时只允许一个 queued/running 任务（创建批次时整批校验，
  409 指出冲突书目）。两个不同语言的任务指向同一文件是合法的（缓存键不同）。
- 服务重启恢复：启动时 `running → interrupted`（前端显示「服务重启中断，可续译」，
  一键 `retry`）；`queued` 保留原顺序继续消费；终态与事件历史不动。
- 任务的最终状态派生：执行正常返回后读回该书 `TranslationProgress`——
  `completed == total` 才记 `completed`，否则 `completed_with_failures` 并保留失败章节清单；
  `translate_epub` 抛异常记 `failed`（含供应商未配置、EPUB 损坏、`read_epub` 失败）。
  特别注意：CLI 的 `translate_epub` 即使部分章节失败也正常返回输出路径，
  Web 层**不得**把它笼统记为成功（沿用收尾报告"如实报告"的口径）。

## 安全与隐私

- **只绑 `127.0.0.1`，无鉴权，页面不设密码。** 这意味着同机任何人/进程都能打开页面、
  看到掩码后的供应商列表、下载书籍、消耗模型额度。文档与页面页脚须明确标注：仅限本机使用，
  不要把端口转发/反代到局域网或公网；将来要做 LAN 部署必须先加鉴权并单独立项评审。
- **API Key 只存后端：** `providers.json` 明文落 `~/.auto-epub/`（与 `.env` 同一信任级别，
  本地单用户前提）；所有读接口只回掩码（形如 `sk-…a1b2`）与 `has_key`；
  PATCH 留空表示不换 Key；连通性测试与报错信息不得回显 Key 或供应商原始响应体。
- **文件路径安全：** 上传的原始文件名只用于展示名与输出名拼装（净化路径分隔符等字符），
  落盘名一律由内容哈希决定；下载与清缓存的路径只从任务库记录取，
  接口不接受客户端传任意 filesystem 路径，防路径穿越与任意文件删除。
- **前端不执行书籍内容：** v1 页面不渲染 EPUB 任何文本/HTML；日志与事件文案一律转义展示
  （防日志里的模型输出文本注入页面）。译出的 EPUB 只作附件下载。
- **CSRF 面（本地限定下的残余风险）：** 浏览器经同源 rewrites 访问 API，
  写操作要求 multipart 或非简单请求头（`Content-Type: application/json` 的预检由同源转发
  自然触发）；此项在本地单用户前提下记为已知残余风险，LAN 化时与鉴权一并解决。
- 本地可达性提醒：`localhost` 页面被本机浏览器打开即视为操作者本人；不要在不可信
  虚拟机/远程桌面环境里跑 `web` 命令并期待隔离。

## 失败模式与边界

| 场景 | 预期行为 |
|------|----------|
| 部分章节失败（块耗尽重试等） | 任务 `completed_with_failures`；输出 EPUB 照常写盘（未完成章为原文/残缺译文，与 CLI 一致）；页面列失败章节并给「续译」入口；下载带警告 |
| 供应商配置缺失/中途被删 | queued 任务开跑前复检档案存在且三项全非空，不通过置 `failed` 并指明档案名；running 中的任务不受档案编辑影响（配置在构建 Agent 时已取走） |
| EPUB 损坏或实为非 EPUB | 上传阶段魔数校验不过则**整批拒绝**（400 并指出文件名，不创建任何任务）；过上传校验后 `read_epub` 仍抛错则该书 `job_failed`，不阻塞同批其余书籍 |
| 同批同书重复上传 | 内容哈希相同 → 同一 `library` 文件；已有活跃任务时 409 拒绝并提示先等当前任务或取消它 |
| 换供应商后续译 | 缓存键不含供应商，已校验块直接命中，只补坏块；`job_started` 事件注明本次 `provider_id/model` 以便追溯 |
| 取消时正卡在长请求里（单块最坏数分钟） | `task.cancel()` 立即生效；该块本次尝试不落事件、不进缓存；续译时整块重来，额度记账与 CLI 中断后重跑相同 |
| 服务进程被杀/断电 | 任务库为 SQLite 事务存储，终态与事件以落库为准；重启后 running→interrupted 可续译；块缓存与进度文件各有原子写，半成品不污染续传 |
| 浏览器关闭/刷新、SSE 断开 | 任务在后端继续；重连带 `after=seq` 补事件；查不到的窗口期靠轮询任务详情兜底 |
| 输出文件名冲突 | `outputs/` 内重名追加序号（` (2)`, ` (3)`…），永不覆盖既有译本；任务行记录最终路径 |
| 磁盘写满/权限不足 | 上传、任务库、缓存写失败要冒泡为 `job_failed` 并带可读原因，不许静默吞错继续翻下一本假装成功（沿用 CLI "失败如实报"） |
| 目标语言为空/非法字符串 | 与 CLI 一样直接接受自由字符串透传给提示词；仅做非空校验，页面下拉只是快捷输入 |
| 图片翻译开关打开但模型不支持视觉 | 与 CLI 现行口径一致：图片阶段失败让位于现有 run 的错误处理，不影响正文已完成部分；任务在正文收尾后按章节口径定态（图片失败不把 `completed` 改判，页面单独提示阶段失败事件） |

## 测试与验收

遵循仓库既有测试约定（`tests/` 不联网、不写真实缓存；构造 EPUB 用内存对象、缓存/日志一律临时目录或 Mock）：

Python 侧新增/扩展用例：

- 注入假供应商（`provider=` 参数）构造 `create_translator`：断言两个 Agent 的模型名、base_url 与假配置一致，全程不发网络请求；不传参数时仍读 `.env`（与现行 `test_config`/`test_client` 覆盖对齐）。
- `config` 校验：三项任一为空时 `get_model_provider` 报错且消息不含假 Key 明文。
- 供应商存储：CRUD、掩码输出不含完整 Key、PATCH 空 Key 保持原值、并发写不撕裂 `providers.json`（写后可被完整解析）、删除被活跃任务引用时返回冲突。
- 任务库：状态迁移合法性、事件 `seq` 单调递增与 `after` 增量读取、重启恢复（running→interrupted、queued 保序）、重复「哈希+语言」活跃任务拒绝。
- 上传：非 EPUB（无魔数/无 `mimetype` 条目/假扩展名）拒绝、超限拒绝、同内容哈希去重落在同一路径。
- 进度回调：用假 chunk Agent 跑小 EPUB，断言事件序列中包含每块每次尝试（含失败与耗尽分支）、`chapter_done` 与 `finalize_chapter` 结论一致；回调抛异常不中断翻译。
- 取消：长任务在块中途取消后置 `cancelled`，且该章未进入 `completed_chapters`、未通过校验的块不在块缓存中（对应红线 6 的回归断言）。
- 输出路径参数：传 `output_file` 时译本落在指定路径；不传时 `book(zh).epub` 同目录规则不变（CLI 回归）。
- 全量回归：`python -m pytest` 与 `uv run ruff check .` / `uv run ruff format .` 全绿；CLI 的 `translate`/`clear` 行为与改动前一致。

前端侧：

- `pnpm -C web run typecheck` / `lint` / `build` 通过（构建含 standalone 产物）。
- 冒烟验收清单（人工，写进 PR 描述逐项勾）：
  1. 导入现有 `.env` 为默认档案 → 供应商列表出现且 Key 为掩码；新建档案测连通成功/失败三类提示正确。
  2. 一次上传 2 本书批量翻译，列表页看状态、详情页 SSE 实时滚动到章/块粒度，与后端日志逐块对上。
  3. 中途取消其中一本 → 状态 `cancelled`；点续译 → 已完成块不重复请求（看日志命中缓存行）、最终译本可下载打开。
  4. 构造一本必有一章失败的书（或用已知会失败的章节）→ 状态 `completed_with_failures`、失败章节可见、下载有警告。
  5. 关闭浏览器再打开 → 任务继续/进度不回退；停掉服务重启 → running 变 interrupted、queued 续跑。
  6. 供应商改模型后新建任务生效、已排队任务仍用旧档案（事件中 `provider` 可追溯）。
  7. `python main.py web` 一条命令拉起并能打开页面；`Ctrl-C` 后两个进程都退出、无残留端口占用。

## 分阶段落地

每阶段独立可合入、可停下；阶段间唯一硬依赖是下行箭头（P1 依赖 P0 的注入接口）。

### P0：引擎侧最小改造（不含任何 Web 代码）

- `auto_epub/config.py`：可注入供应商对象 + 三项全必填校验。
- `auto_epub/client.py`：`provider=` 参数透传到两个 Agent 工厂。
- `auto_epub/translator.py`：`output_file=`、`progress_callback=` 可选参数；
  `auto_epub/chunk_translator.py`：在 `chunk_result` 同点调用回调。
- 测试：本节 Python 用例中属于注入/回调/输出路径的部分；CLI 全量回归。
- 出口标准：CLI 行为与改动前完全一致（同一本书同一命令产出相同路径与日志口径）。

### P1：FastAPI 后端

- 新增 `auto_epub/web/` 全部模块（`app/providers/store/worker/schemas/uploads`）。
- `pyproject.toml` 加 `web` optional extra 并 `uv lock`。
- API 按「API 契约」表实现，含 SSE、任务库恢复、单 worker 队列、409 防重复。
- 测试：本节其余 Python 用例（存储、上传、状态机、取消、SSE 补发）。
- 出口标准：`curl` 即可完成「建档案 → 传书建批 → 看事件流 → 取消 → 续译 → 下载」全链路。

### P2：Next.js 前端

- 新建 `web/`：Next App Router + TS + rewrites，四张页面（列表、新建批量、批次详情、供应商设置）。
- `types.ts` 与后端 `schemas.py` 对齐；`useJobEvents` 实现 SSE + 轮询兜底。
- 出口标准：「测试与验收」的冒烟清单 1–6 项在浏览器内可走通。

### P3：启动与文档

- `cli.py` 新增 `web` 命令（缺依赖/未构建时明确报错；生产模式两进程同启同停）。
- 文档：`README.md` 加 Web 使用章节（安装 extra、构建、启动、端口与安全警告）、
  `docs/ARCHITECTURE.md` 追加 Web 分层与"串行队列由日志单例决定"的结论、
  `docs/FILE_MAPPING.md` 登记新文件、根目录 `CLAUDE.md` 仅补命令索引（遵循其文档分工：设计写 ARCHITECTURE）。
- 出口标准：冒烟清单第 7 项通过（一行命令从冷启动到可用页面）。

### P4（后续，本文档只留口子，不在本方案承诺）

- 多本书真并行：前置重构日志单例为实例传递（或 ContextVar），再把 `WEB_CONCURRENCY` 放开；
  届时重新评审红线 4/5 的覆盖面。
- LAN/多用户：鉴权、每用户 Key 隔离、审计日志——与回环无鉴权前提互斥，须独立方案。
- 书稿预览/对照、术语表查看、按任务覆盖温度/推理强度等高级参数（开放预算类参数前须先立校验规则）。
- 暂停语义、任务删除与书库管理（删原件/译本/缓存的批量入口）。

## 保持不变的承诺

- CLI 全部命令（`translate`/`clear`/`version`）的参数、输出路径规则、缓存格式、
  日志文件与 `DATA` JSON 口径不变；Web 是加法，不是替代。
- `~/.auto-epub/.env` 继续作为 CLI 的默认供应商来源；Web 的 `providers.json` 与它并存，
  导入动作只读不写回 `.env`。
- 断点续传语义不变：Web 的「续译」= CLI 的「用同一命令再跑一次」，都靠章节缓存 +
  块内容哈希缓存只补没过校验的部分；判定不完整的章节在两边都不标记完成。
- 任何阶段都不改动块级提示词、接力包、分块器与校验器的既有行为；
  Web 读到的进度与失败结论全部派生自引擎自身落盘的进度与事件，不自立第二真相源。
