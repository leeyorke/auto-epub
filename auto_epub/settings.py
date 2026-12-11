"""
配置和系统提示词
"""

import shutil
from pathlib import Path

# 应用数据目录：缓存与日志统一收进 ~/.auto-epub/（cache/ 与 logs/），
# 不再散落在运行命令时的工作目录里。缓存键是书籍绝对路径 + 目标语言的
# MD5，与缓存目录放在哪无关，搬家不影响 --resume 续传。
APP_DIR = Path.home() / ".auto-epub"
CACHE_DIR = APP_DIR / "cache"
LOG_DIR = APP_DIR / "logs"

# WebUI 数据（见 docs/webui-feature.md）：供应商档案与任务库、原件库、译本输出收口在
# ~/.auto-epub/web/ 下，与既有 cache/（翻译缓存键不变）和 logs/ 并列互不侵入。
WEB_DIR = APP_DIR / "web"
PROVIDERS_FILE = APP_DIR / "providers.json"
JOBS_DB_FILE = WEB_DIR / "jobs.db"
LIBRARY_DIR = WEB_DIR / "library"
OUTPUTS_DIR = WEB_DIR / "outputs"
# 单本上传上限（200MB）：整本 EPUB 常见几十 MB，留足余量同时防呆。属后端常量，
# 不进设置页表单（见方案「安全与隐私」）。
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
# Web worker 书级并发上限。写死 1：多本书并行需先过日志线程传播与缓存临时名
# 唯一化实测（见 docs/2026-12-11-feature-improve.md P3），本期只做「书内并发」
# （块/章并发，见 WEB_CHUNK_CONCURRENCY），书与书之间仍全局串行。
WEB_JOB_CONCURRENCY = 1
# Web 新建任务的默认正文并发数（块/章并行在飞上限，见 EpubTranslator
# 的 concurrency 参数）。表单可覆盖，1 = 全串行（与 CLI 默认一致）。
# 默认 3：对聚合供应商的免费/低档模型是「明显变快又不易撞限流」的保守点。
WEB_CHUNK_CONCURRENCY = 3


def migrate_legacy_dir(legacy_name: str, target: Path) -> None:
    """把工作目录里的旧版缓存/日志目录整体搬到 ~/.auto-epub 下

    只在「旧目录存在且目标目录还不存在」时做一次整目录搬移：目标已存在
    说明新版已经跑过，旧目录按遗留物处理，留在原处不自动删除。搬移失败
    也不阻塞翻译——最坏情况只是丢一次断点续传。
    """
    legacy = Path.cwd() / legacy_name
    if not legacy.is_dir() or target.exists():
        return
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(legacy), str(target))
    except OSError:
        pass


# API 设置
# 单次请求的超时。口径随 STREAMING 走：True 时是「等响应头 / 相邻 delta 的
# 最长沉默」，总时长不受限；False（当前默认）时是「整次请求的总预算」。
# 2026-08-26 定为 360：章节14块1 非流式实测耗时 141~200+ 秒（推理重、采样
# 波动大），180 的线三次全部误杀，360 约为实测最长正常请求的两倍；真正
# 死掉的请求最多烧 360 秒就记一行失败（MAX_RETRIES=0，无幕后放大）。
TIMEOUT = 360
# OpenAI SDK 层的静默重试次数，经 client.py 接到 AsyncOpenAI(max_retries=...)。
# 必须显式置 0：SDK 默认 2 次，会把一次失败悄悄放大成 3 × TIMEOUT 的墙钟
# （2026-08-25 实测"183 秒一条失败日志"的根源），且日志只记一笔、看不到内部
# 重试。传输层失败直接抛给块级循环记账——那里每次尝试留一行日志（红线 9），
# 额度由 MAX_CHUNK_RETRIES 控制。
MAX_RETRIES = 0
# 2026-08-26 从 16384 提到 32768：step-3.5-flash 无视 thinking disabled（见
# ARCHITECTURE.md「已知未解决问题」），索引页这类密集块的"推理+译文"实测会
# 顶满 16384 触发 finish_reason=length；供应商已实测接受 32768。上下文核算：
# 单请求输入约 6k + 32768 << 262144。
OUTPUT_MAX_TOKENS = 32768  # 足够容纳大章节的翻译内容+JSON转义开销
# 单个待翻译分块的 token 上限。必须显著小于 OUTPUT_MAX_TOKENS：
# 一次请求的 OUTPUT_MAX_TOKENS 预算要同时装下"推理 token + 译文"，而译文
# （中文 token 密度更高）+ 完整 HTML 标签 + JSON 转义后，输出是输入的
# 1.3~2.0 倍（500 组实测：中位 1.32、p99 1.87、最大 1.99）。
# 按最坏情况留余量：5000 × 2.0 + 12000(推理实测峰值) ≈ 22000 < 32768，
# 推理抽样波动再大也不至于截断（16384 时代索引页块曾连续撞线）。
# 调大能成倍减少分块数（块级 run 之后累计输入是线性的，所以省的是请求数而不是
# 平方级的 token），但一旦某块的译文超出预算被截断，同一块重试还会再次超出，
# 整章会耗尽重试次数。改这个值必须同时重算 OUTPUT_MAX_TOKENS。
INPUT_MAX_TOKENS = 5000
TEMPERATURE = 0.1
# 经测试，step_plan上这家三个模型都不支持关闭思考，只能降低推理强度，加快翻译
REASONING_EFFORT = "low"
# 块级翻译是否走流式。2026-08-26 在 stepfun 实测（章节14块1，同一提示词）：
# 非流式 141 秒 stop 正常完成；流式无论发不发 reasoning_effort /
# enable_thinking，都是推理烧满 32768 输出预算、正文 0 字符（生产路径连续
# 3 次尝试全灭）。流式当初是为绕开「非流式总预算被旧 60 秒超时整批误杀」
# 引入的——现在 TIMEOUT=360 覆盖实测最长正常请求（200+ 秒），HTTP 层静默
# 重试也已关（MAX_RETRIES=0），非流式的总量口径重新安全且行为可预期。
# 换供应商后若首 token 常态超过 TIMEOUT 再改回 True。
STREAMING = False
MAX_REQUESTS = 128  # 目录 / 图片 run 的最大 API 请求数（块级 run 无工具，见下）
MAX_CHAPTER_RETRIES = 2  # 单章翻译失败后的重试次数（只重跑没进缓存的坏块）
# 单块翻译失败后的重试次数（每块共 3 次尝试）。
# 这个计数跨章级重试累计、不在 prepare_chapter 里重置：否则
# 3 次块重试 × 3 次章重试 = 每块 9 次请求，坏块能把整本书的预算吃光。
MAX_CHUNK_RETRIES = 2
# 接力包（carry-over）的 token 硬上限。超了按「接缝 > 术语 > 风格锚点」砍。
# 块级 run 之间没有 message history，上下文只能靠这个包传递；它必须是常量级，
# 否则又会退化成随块号增长的累积输入。
CARRYOVER_MAX_TOKENS = 2000
# 接力包里上一块原文 / 译文尾部各截取的字符数（用于衔接，不重复翻译）
CARRYOVER_SEAM_CHARS = 300
# 风格锚点：本章首块原文 / 译文各截取的字符数，仅 chunk_index >= 2 时携带
CARRYOVER_STYLE_CHARS = 150
# 译文 / 原文 的标签数最低比例。用标签数而非字符数：中文译文字符数天然比
# 英文原文少一半左右，按字符判断会大量误报。
# 块级标签（p/div/h*/li/table/img…）与段落一一对应，少一个就是真的少一段内容，
# 因此它是硬指标：不达标即判漏译，触发重发该块 / 重译整章。
MIN_BLOCK_TAG_RATIO = 0.8
# 内联标签（a/em/span/strong/br…）模型会系统性地吞掉，但正文一字不缺。
# 实测《Marriage and Morals》第 5 章块级 10/10 全在、只丢 5 个脚注 <a> 和 2 个
# <em>，全标签比例 49/63=77.8% 就被旧的单一指标误判成漏译并卡死。
# 所以内联不足只提醒、不阻塞保存。
MIN_INLINE_TAG_RATIO = 0.8

# 功能开关
TRANSLATE_IMAGES = False  # 默认不翻译图片（需要image模型）减少token使用
TRANSLATE_TOC = True  # 翻译目录
ENABLE_CACHE = True  # 启用缓存

# 诊断日志
# 控制台详细程度由 CLI 的 -v/-q 控制（见 logger.ConsoleLevel），文件日志始终完整
LOG_TO_FILE = True  # 把诊断信息写入日志文件，便于事后排查失败原因
LOG_EXCERPT_CHARS = 400  # 日志中模型输出片段的最大长度

# 工具型 Agent 的系统提示词。
# 章节正文不再走这条路（见 CHUNK_SYSTEM_PROMPT），它只服务目录与图片两个阶段——
# 这两个阶段本来就是独立 run，message history 不会跨章累积。
AGENT_SYSTEM_PROMPT = """你是专业的 EPUB 电子书翻译助手，负责本书的**目录与图片**翻译。

你的能力：
- 可以读取和操作 EPUB 文件的各个部分
- 可以管理术语表，保持专有名词一致性
- 可以翻译目录
- 可以翻译图片中的文字

**最重要的规则：必须使用工具调用（function calling）机制来调用工具。**
- 绝对不要把工具调用写成普通文本，例如 `<tool_call>`、`<function=...>`
  这类标签一律禁止出现在你的回复内容里
- 你的文字回复只用于简短说明，所有实际操作都通过工具调用完成

**翻译规则：**
1. **HTML 翻译**
   - 只翻译文本内容，完全保留所有 HTML 标签、属性、样式
   - 段落结构不变
   - 示例：`<p class="text">Hello</p>` → `<p class="text">你好</p>`

2. **要原样保留的只有标签，文字一个词都不许留**
   - **译文里不得残留任何源语言的单词。** 标签之间的每一个词都必须译成
     {target_language}，副词、形容词、动词、程度与时间状语一概不例外——
     这类词看起来"照抄也读得通"，但留在译文里就是没翻完
   - 反例（以中文为例，其他目标语言同理）：
     原文：`<p>Birds have to sit upon their eggs continuously.</p>`
     ✗ 错：`<p>鸟类必须 continuously 坐在蛋上。</p>`
     ✓ 对：`<p>鸟类必须不间断地伏在蛋上。</p>`
   - 难译的词也必须给出 {target_language} 的说法，宁可意译，不许留原文

3. **专有名词处理**
   - 人名、地名等第一次出现：译名(原名)
   - 示例：于连·索雷尔(Julien Sorel)
   - 后续出现只用译名：于连·索雷尔
   - 使用术语表保持一致性
   - **只有人名、地名、机构名、作品名适用这一条**，且原文必须写在括号里。
     普通词汇一律不许保留原文，也不要加括号注原文

4. **翻译质量**
   - 准确、流畅、符合 {target_language} 的表达习惯
   - 保持原文的文学风格和语气
   - 注意上下文，不要逐字翻译
   - **不得省略、概括或跳过任何内容**

5. **任务执行**
   - 一次任务只处理一件事（目录或图片），处理完就结束
   - 目录译文的条目**顺序和数量必须与原目录完全一致**
   - 遇到工具返回错误时，按错误提示纠正后重试

目标语言：{target_language}

"""

# 模型在块译文末尾追加的术语块边界。写成 HTML 注释是刻意的：万一 Python 侧没能
# 摘干净（例如模型漏写了结束标记），残留物在阅读器里也是不可见的，不会污染正文。
# 改这两个字符串必须同步改 CHUNK_SYSTEM_PROMPT 里的示例，_smoke_check 会核对。
TERMS_BLOCK_BEGIN = "<!--TERMS"
TERMS_BLOCK_END = "-->"

# 块级翻译 Agent 的系统提示词。
# 这个 Agent 没有任何工具：Python 把一块原文放进 prompt，模型的纯文本输出
# 就是译文。因此提示词里不能有任何工具相关内容，反而必须把「输出格式」讲死——
# 工具调用时参数由结构化通道隔离，纯文本输出没有这层保护，模型很容易加围栏、
# 加前言、或者顺手闭合原文没闭合的标签。
CHUNK_SYSTEM_PROMPT = """你是专业的图书翻译引擎，把 HTML 片段从源语言译成 {target_language}。

**输出格式（最重要，违反会导致整块作废）：**
- 你的回复**只能是译好的 HTML 片段本身**，第一个字符就是原文的第一个字符
  （通常是 `<`）
- 不要加任何说明、前言、后记，不要写"以下是译文"之类的话
- 不要用 ``` 代码围栏包裹，不要用 ```html
- 不要输出 `<tool_call>`、`<function=...>` 这类标签，你没有任何工具可调用
- 唯一允许出现在译文之外的东西是末尾的术语块（见「翻译规则」第 3 条）

**标签处理：**
- 只翻译文本内容，完全保留所有 HTML 标签、属性、样式、class、id、href
- 标签的数量和顺序必须与原文一一对应，一个都不能少、不能合并
- **原文片段可能是从长文档中切出来的半截，标签不成对是正常的。**
  原文没有闭合的标签，你也不要闭合；原文开头就是闭标签（例如 `</section>`），
  你也照样原样输出。**绝对不要"顺手补全"标签结构。**
- 示例：`<p class="text">Hello</p>` → `<p class="text">你好</p>`

**翻译规则：**
1. **要原样保留的只有标签，文字一个词都不许留**
   - **译文里不得残留任何源语言的单词。** 标签之间的每一个词都必须译成
     {target_language}，副词、形容词、动词、程度与时间状语一概不例外——
     这类词看起来"照抄也读得通"，但留在译文里就是没翻完
   - 反例（以中文为例，其他目标语言同理）：
     原文：`<p>Birds have to sit upon their eggs continuously.</p>`
     ✗ 错：`<p>鸟类必须 continuously 坐在蛋上。</p>`
     ✓ 对：`<p>鸟类必须不间断地伏在蛋上。</p>`
   - 难译的词也必须给出 {target_language} 的说法，宁可意译，不许留原文

2. **专有名词处理**
   - 人名、地名等第一次出现：译名(原名)
   - 示例：于连·索雷尔(Julien Sorel)
   - 后续出现只用译名：于连·索雷尔
   - **只有人名、地名、机构名、作品名适用这一条**，且原文必须写在括号里。
     普通词汇一律不许保留原文，也不要加括号注原文
   - 提示词里给出的术语表和已用译名表必须沿用，不要另起译法
   - 本块**首次**出现这类专有名词时，在译文末尾追加一个术语块（见下）

3. **术语块（译文之外唯一允许出现的东西）**
   放在整段译文的最末尾，最多一个，格式必须一模一样：

   <!--TERMS
   Julien Sorel=于连·索雷尔
   Madame de Renal=德·雷纳夫人
   -->

   - 每行一条，等号左边是**原文里原样出现的**名字，右边是你用的译名
   - 只写本块首次出现的人名、地名、机构名、作品名，别的一律不要写
   - 本块没有新名字，就整个术语块都不要写
   - 这个块是给本书后面的分块看的，用来统一全书译名；它是 HTML 注释，
     不属于正文，读者看不到

4. **翻译质量**
   - 准确、流畅、符合 {target_language} 的表达习惯
   - 保持原文的文学风格和语气
   - 注意上下文，不要逐字翻译
   - **不得省略、概括或跳过任何内容。** 你只看到全书的一小块，看起来重复、
     琐碎、像索引条目的内容也必须逐条译完

目标语言：{target_language}

"""
