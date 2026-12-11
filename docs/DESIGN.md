---
name: "Marginalia 旁注"
description: "为本地 EPUB 批量翻译工作台设计的『书籍工坊』视觉系统：暖纸底色、墨黑主操作、朱砂印章品牌点缀、书口刷金的进度光泽、翠玉色完成态；中文衬线标题 + 精密等宽遥测。"
version: 1.0
locale: zh-CN
---

# Marginalia 旁注 · 设计系统

> 给实现者（人或 AI 编码代理）的说明
> 1. 只改前端表现层，**不改任何后端接口、路由、字段名**。
> 2. 先落地「§2 设计令牌」的 CSS 变量，再按「§11 落地顺序」逐页替换。
> 3. 所有文案保持简体中文，技术标识符（`OpenRouter`、`meta/muse-ember-1.1:free`、`127.0.0.1`、`.epub` 文件名、日志事件名）原样保留。
> 4. 不引入重型框架。纯 CSS 变量 + 少量原生 JS 即可；若已使用 Tailwind，把 §2 的变量映射进 `theme.extend` 即可。

---

## 1. 设计理念

**一句话：把"翻译工具"做成"出版工坊"。**

当前界面的问题不是"蓝色不好看"，而是：浏览器默认控件裸露、整页内容挤在窄列里两侧大面积空白、所有元素同等重要（没有层级）、状态靠文字而非视觉、日志是一堵未经处理的文字墙。

Marginalia 的解法围绕「书」这个隐喻，每一个视觉决定都能回答"这和书有什么关系"：

| 隐喻 | 落到界面上 |
|---|---|
| **纸** | 暖米色画布 `#F6F2EA`，轻微纸张颗粒，而不是冷灰白 |
| **墨** | 主按钮、标题、正文使用墨黑 `#16140F`——克制、昂贵、不抢戏 |
| **书口刷金** | 「进行中」的进度条使用金色渐变 + 流光，像烫金书口在转动 |
| **翠玉** | 「已完成」使用深翠玉绿，沉稳而非荧光绿 |
| **朱砂印章** | 品牌 Logo 是一枚"译"字印章；任务完成时盖章动画——整个产品唯一的"庆祝时刻" |
| **旁注 (marginalia)** | 元信息（作者、供应商、块数）以小号灰字排在标题旁侧，像书页边的批注 |

**三条设计原则**

1. **每屏只有一个主角。** 任务列表的主角是进度，新建页的主角是拖拽区，详情页的主角是章节矩阵与实时日志。
2. **状态可以"看见"而不只是"读到"。** 颜色 + 形状 + 动效三重编码，色盲用户也能区分。
3. **数据是一等公民。** 所有数字（块数、百分比、章节、时间）一律等宽 + `tabular-nums`，实时更新不抖动。

---

## 2. 设计令牌（Design Tokens）

直接复制进全局样式的 `:root`。

```css
:root {
  /* ── 表面 Surface ───────────────────────── */
  --paper:        #F6F2EA;   /* 页面画布（暖纸） */
  --card:         #FFFDF9;   /* 抬升卡片 */
  --well:         #EFE9DC;   /* 内嵌凹槽：进度轨道、dropzone、统计条 */
  --line:         #E6DFCF;   /* 发丝边框 */
  --line-strong:  #D5CCB6;   /* 悬停/输入框边框 */

  /* ── 文字 Ink ───────────────────────────── */
  --ink:          #16140F;   /* 标题、正文、主按钮底色 */
  --ink-2:        #3B372E;   /* 次级正文 */
  --muted:        #6E675A;   /* 元信息（对比度 ≥ 5:1） */
  --faint:        #A39B8A;   /* 占位符、禁用 */

  /* ── 语义色 Semantic ────────────────────── */
  --seal:         #D2452B;   /* 朱砂：仅用于品牌印章、焦点环、文本选区、悬停下划线。绝不表示状态 */
  --seal-soft:    #FBE9E4;

  --gilt-1:       #EDBB55;   /* 刷金：进行中（渐变亮端） */
  --gilt-2:       #C98A1B;   /* 刷金：进行中（渐变深端） */
  --gilt-soft:    #FBF1D9;
  --gilt-ink:     #7A4F06;   /* 进行中徽章文字 */

  --jade:         #17795E;   /* 翠玉：已完成 / 连通正常 */
  --jade-soft:    #E1F1EA;
  --jade-ink:     #0D5240;

  --crimson:      #B42318;   /* 绯红：失败 / 删除 / 取消（只用于文字、图标、描边、浅底） */
  --crimson-soft: #FCE8E6;

  --pending:      #8C8574;   /* 等待中 */

  /* ── 日志控制台（始终深色，浅色/深色主题通用）── */
  --console:        #14120E;
  --console-2:      #1C1913;
  --console-line:   #2A261D;
  --console-text:   #D9D2C0;
  --console-dim:    #7D7664;
  --log-info:       #8FB4FF;
  --log-ok:         #5FD3A6;
  --log-gilt:       #F0C060;
  --log-err:        #FF8A78;

  /* ── 字体 ───────────────────────────────── */
  --font-display: "Newsreader", "Noto Serif SC", "Source Han Serif SC", "Songti SC", Georgia, serif;
  --font-ui:      "Inter", "Noto Sans SC", "PingFang SC", "Microsoft YaHei UI", system-ui, sans-serif;
  --font-mono:    "JetBrains Mono", "Sarasa Mono SC", "Cascadia Mono", "Noto Sans Mono CJK SC", ui-monospace, monospace;

  /* ── 间距（4px 网格）───────────────────── */
  --s-1: 4px;  --s-2: 8px;  --s-3: 12px; --s-4: 16px;
  --s-5: 20px; --s-6: 24px; --s-8: 32px; --s-10: 40px; --s-14: 56px;

  /* ── 圆角：内层永远比外层小一级 ─────────── */
  --r-sm: 6px;    /* 徽章内元素、小按钮 */
  --r-md: 8px;    /* 按钮、输入框 */
  --r-lg: 12px;   /* 卡片 */
  --r-xl: 16px;   /* 大面板：控制台、英雄区 */
  --r-full: 999px;

  /* ── 阴影：暖色调，极轻 ──────────────────── */
  --shadow-1: 0 1px 0 rgba(40,28,10,.04);
  --shadow-2: 0 6px 20px -8px rgba(40,28,10,.14), 0 1px 0 rgba(40,28,10,.04);
  --shadow-3: 0 18px 44px -16px rgba(40,28,10,.24);

  /* ── 动效 ───────────────────────────────── */
  --ease-out:   cubic-bezier(.16, 1, .3, 1);   /* 入场、进度 */
  --ease-snap:  cubic-bezier(.2, 0, 0, 1);     /* 状态切换 */
  --ease-in:    cubic-bezier(.4, 0, 1, 1);     /* 退场 */
  --t-fast: 120ms;  --t-base: 220ms;  --t-slow: 600ms;

  color-scheme: light;
}

/* 深色主题：跟随系统，同时允许 [data-theme="dark"] 手动覆盖 */
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) { /* 同下 */ }
}
:root[data-theme="dark"] {
  --paper: #100F0C;  --card: #17150F;  --well: #1F1C15;
  --line: #2A261D;   --line-strong: #3A3528;
  --ink: #F3EEE2;    --ink-2: #D2CBBA;  --muted: #A39B8A;  --faint: #6E675A;
  --seal: #F0664A;   --seal-soft: #3A1D17;
  --gilt-soft: #33280F;  --gilt-ink: #F0C060;
  --jade: #4CC9A0;   --jade-soft: #12312A;  --jade-ink: #7FE0BF;
  --crimson: #FF8A78; --crimson-soft: #3A1B17;
  --console: #0B0A08; --console-2: #12100C;
  --shadow-2: 0 6px 20px -8px rgba(0,0,0,.6);
  color-scheme: dark;
}

/* 全局基础 */
html { background: var(--paper); }
body {
  margin: 0; color: var(--ink); font: 400 14px/22px var(--font-ui);
  -webkit-font-smoothing: antialiased; text-rendering: optimizeLegibility;
  font-variant-numeric: tabular-nums;
  /* 极淡金色晕染 + 纸张颗粒，赋予"暖纸"质感 */
  background:
    radial-gradient(900px 420px at 85% -120px, rgba(237,187,85,.16), transparent 70%),
    var(--paper);
}
body::before { /* 颗粒层，3% 不透明度，不拦截点击 */
  content:""; position: fixed; inset: 0; pointer-events: none; z-index: 0; opacity: .035;
  background-image: url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='160' height='160'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='2'/></filter><rect width='100%' height='100%' filter='url(%23n)'/></svg>");
}
::selection { background: var(--seal); color: #fff; }
:focus-visible { outline: 2px solid var(--seal); outline-offset: 2px; border-radius: var(--r-sm); }
```

**配色使用铁律**

| 颜色 | 允许 | 禁止 |
|---|---|---|
| `--ink` 墨黑 | 主按钮底色、标题、正文 | 大面积铺色 |
| `--seal` 朱砂 | Logo 印章、焦点环、选区、完成盖章 | 状态徽章、按钮底色、进度条 |
| `--gilt` 刷金 | 进行中的进度条/圆点/徽章 | 文字（用 `--gilt-ink`），对比度不够 |
| `--jade` 翠玉 | 已完成、连通成功 | 装饰 |
| `--crimson` 绯红 | 失败文字、删除/取消的文字与描边 | **实心大按钮**（危险操作要"安静地危险"） |

---

## 3. 字体与排版层级

### 3.1 字体角色

| 角色 | 字体 | 用在哪里 |
|---|---|---|
| **Display 衬线** | Newsreader（拉丁）+ Noto Serif SC（中文） | 页面大标题、**书名**、英雄数字旁的标题 |
| **UI 无衬线** | Inter + Noto Sans SC | 导航、按钮、表单、正文 |
| **Mono 等宽** | JetBrains Mono + Sarasa Mono SC | 日志、API Key、Base URL、模型名、全部数字遥测 |

**中文字体落地注意（重要）**

- 拉丁字体写在字体栈**前面**，中文字体在后面，这样英文/数字用品牌字体、汉字自动回退到 Noto。
- 本工具跑在 `127.0.0.1`，**不要依赖 Google Fonts CDN**。用 `@fontsource` 自托管：`@fontsource-variable/inter`、`@fontsource-variable/newsreader`、`@fontsource/jetbrains-mono`、`@fontsource/noto-serif-sc`。`@fontsource/noto-serif-sc` 已按 `unicode-range` 切片，只会加载页面实际用到的汉字片段，体积可控。
- Noto Serif SC 仅用于 Display 层（标题与书名）；正文不要用，避免整页下载大字体。
- 所有 `@font-face` 必须 `font-display: swap`。
- Windows 上没有高品质中文衬线系统字体，所以**一定要自托管**，否则标题会退回宋体，效果会掉一个档次。

### 3.2 字阶

```yaml
typography:
  display-xl:  { font: display, size: 56px, line: 56px, weight: 500, tracking: -0.03em }   # 英雄数字 "100%"
  display:     { font: display, size: 36px, line: 44px, weight: 500, tracking: -0.02em }   # 页面标题（中文用 600）
  title:       { font: display, size: 20px, line: 28px, weight: 500, tracking: -0.01em }   # 书名（卡片内）
  heading:     { font: ui,      size: 16px, line: 24px, weight: 600, tracking: -0.01em }   # 区块标题
  body:        { font: ui,      size: 14px, line: 22px, weight: 400 }
  body-sm:     { font: ui,      size: 13px, line: 20px, weight: 400 }
  label:       { font: ui,      size: 12px, line: 16px, weight: 500, tracking: 0.02em }
  overline:    { font: ui,      size: 11px, line: 14px, weight: 600, tracking: 0.12em }    # 页面标题上方的小标签
  mono:        { font: mono,    size: 12.5px, line: 20px, weight: 400 }
  mono-num:    { font: mono,    size: 13px, line: 18px, weight: 500, features: "tnum, zero" }
```

### 3.3 排版规则

- **每个页面头部固定结构**：`overline`（如 `TRANSLATION STUDIO` 或中文 `翻译工坊`）→ `display` 标题 → `body` 灰色说明。留出 `--s-2` 与 `--s-3` 的呼吸。
- **书名永远用 Display 衬线**；作者、出版年等旁注用 `body-sm` + `--muted`。
- 数字、百分比、时间戳、Key、URL、模型名：`font-family: var(--font-mono)`，且 `font-variant-numeric: tabular-nums`。
- 行宽：说明段落 `max-width: 62ch`，不要让文字拉满整屏。
- 中文不使用全大写与字距拉伸；`overline` 在中文里用 `letter-spacing: .12em` 即可。

### 3.4 文件名 → 书名解析（**直接提升观感最大的一个小改动**）

现在的书名是原始文件名：`How Economics Explains the World_ A Short History of -- Andrew Leigh -- US, 2024.epub`。前端按下面规则拆成三层展示：

1. 去掉末尾 `.epub`，得到 `stem`。
2. 按 ` -- ` 切分：`[标题, 作者, 出版信息…]`；若只有 1 段，则整段作标题。
3. 标题里 `_ ` → `: `（Calibre 文件名常把冒号替换成下划线）。
4. 展示：**标题**（Display 衬线 20px，最多 2 行省略）／作者（`body-sm` `--muted`）／`.epub` 以小号等宽 chip 呈现在悬停提示中。
5. 完整原始文件名放进 `title` 属性，悬停可见，同时保证"下载译本"的文件名不变。

---

## 4. 布局与栅格

- **外壳**：顶栏 + 居中内容，`max-width: 1120px`，水平内边距 `32px`（<768px 为 `16px`）。取代现在窄列居中、两侧大片空白的做法。
- **12 栅格**，`gap: 24px`。
- **顶栏**：高 `60px`，`position: sticky; top: 0`，背景 `color-mix(in srgb, var(--paper) 78%, transparent)` + `backdrop-filter: blur(14px) saturate(1.2)`；滚动后出现 1px `--line` 底线（IntersectionObserver 切换 class，不监听 scroll 事件）。
- **页脚**：本机监听提示作为极安静的一行状态：`font: 12px/16px`、`--faint`、居中、前置一枚 6px 翠玉圆点，文案不变，不做警告横幅。
- **页面纵向节奏**：页头与内容 `40px`；区块之间 `32px`；卡片内部 `20–24px`。
- **响应式**：`<1024px` 两栏→单栏，设置面板移到文件区下方；`<768px` 任务行由横排变为竖排卡片，操作按钮折叠进 `⋯` 菜单。

### 顶栏结构

```
┌──────────────────────────────────────────────────────────────────────────┐
│ [译] EPUB 翻译器     ⟦ 任务列表 · 新建翻译 · 供应商设置 ⟧        ● OpenRouter  │
└──────────────────────────────────────────────────────────────────────────┘
```

- **Logo**：`28×28` 朱砂圆角方块（`--r-sm`，微旋转 `-4°`），内部白色 Display 衬线字「译」，像一枚印章；右侧是 `EPUB 翻译器` 字标（`heading`，600）。
- **导航**：分段胶囊（segmented），容器 `--well` 底、`--r-full`、内边距 `3px`；当前项有一块 `--card` 底 + `--shadow-1` 的"滑块"，**切换时滑块用 `transform` 平移到新位置**（`220ms var(--ease-out)`），而不是各项各自变色。非当前项 `--muted`，悬停 `--ink`。
- **右侧供应商状态**：`6px` 翠玉圆点 + `OpenRouter`（`label`，`--muted`），点击跳转到供应商设置。若最近一次测试失败则圆点变 `--crimson`。

---

## 5. 通用组件规范

### 5.1 按钮

| 变体 | 样式 | 用途 |
|---|---|---|
| **Primary** | 底 `--ink`，字 `--paper`，高 36px，圆角 `--r-md`，字重 500；悬停底 `#2A261D` + `translateY(-1px)` + `--shadow-2`；按下 `scale(.98)` | 每屏仅一个：开始翻译 / 下载译本 / 保存供应商 |
| **Secondary** | 底 `--card`，1px `--line-strong`，字 `--ink`；悬停底 `--well` | 查看、续译、编辑、刷新 |
| **Ghost** | 无底无边，字 `--muted`；悬停底 `--well`、字 `--ink` | 清除缓存、次要操作 |
| **Danger-ghost** | 同 Ghost，字 `--crimson`；悬停底 `--crimson-soft` | 取消、删除（**不做红色实心大按钮**） |
| **Icon** | 32×32，圆角 `--r-md`，Lucide 图标 16px / 1.5px 描边 | 行内操作、复制、刷新 |

- 带图标按钮：图标在文字左侧，间距 8px。`下载译本` 用 `download` 图标；`续译` 用 `rotate-ccw`；`查看` 用 `arrow-up-right`。
- **加载态**：按钮文字保留，左侧出现 14px 旋转描边环，宽度不变（避免布局跳动），禁点。
- **图标库**：统一 [Lucide](https://lucide.dev)，内联 SVG，`stroke-width: 1.5`。

```css
.btn { display:inline-flex; align-items:center; gap:8px; height:36px; padding:0 14px;
  border-radius:var(--r-md); font:500 13px/1 var(--font-ui); cursor:pointer;
  border:1px solid transparent; transition: transform var(--t-fast) var(--ease-snap),
  background-color var(--t-fast) var(--ease-snap), box-shadow var(--t-fast) var(--ease-snap), color var(--t-fast); }
.btn:active { transform: scale(.98); }
.btn-primary { background:var(--ink); color:var(--paper); }
.btn-primary:hover { background:#2A261D; transform:translateY(-1px); box-shadow:var(--shadow-2); }
.btn-secondary { background:var(--card); color:var(--ink); border-color:var(--line-strong); }
.btn-secondary:hover { background:var(--well); }
.btn-ghost { background:transparent; color:var(--muted); }
.btn-ghost:hover { background:var(--well); color:var(--ink); }
.btn-danger-ghost { background:transparent; color:var(--crimson); }
.btn-danger-ghost:hover { background:var(--crimson-soft); }
```

### 5.2 状态徽章

高 `22px`、`--r-full`、左右内边距 `8px`、`label` 字号；左侧 `6px` 圆点。

| 状态 | 底 | 字 | 圆点 |
|---|---|---|---|
| 翻译中 | `--gilt-soft` | `--gilt-ink` | `--gilt-2`，带向外扩散的脉冲环（1.6s 循环） |
| 已完成 | `--jade-soft` | `--jade-ink` | `--jade`，静态 |
| 失败 | `--crimson-soft` | `--crimson` | `--crimson`，静态 |
| 排队中 / 已取消 | `--well` | `--muted` | `--pending` |

```css
.dot-live { position:relative; width:6px; height:6px; border-radius:50%; background:var(--gilt-2); }
.dot-live::after { content:""; position:absolute; inset:-3px; border-radius:50%;
  border:1.5px solid var(--gilt-2); animation: ping 1.6s var(--ease-out) infinite; }
@keyframes ping { from { transform:scale(.6); opacity:.9 } to { transform:scale(1.6); opacity:0 } }
```

### 5.3 进度条（全站最核心的视觉部件）

- **条本身不再叠字**。现在的"文字压在进度条上"可读性差。新结构：`[条 ▬▬▬▬▬▬▬▬░░]  77%` 右侧并排一个 `mono-num` 百分比，下方一行 `body-sm` `--muted` 写 `33 / 43 块`。
- 轨道 `--well`、高 `8px`（英雄区 `12px`）、`--r-full`。
- 填充：进行中为 `linear-gradient(90deg, var(--gilt-2), var(--gilt-1))`；已完成切换为纯 `--jade`；失败为 `--crimson`。
- **进行中带流光**：一道半透明白光从左向右扫过（1.8s，`transform` 动画，非 `width`）。
- 宽度变化 `transition: width 600ms var(--ease-out)`，轮询/SSE 更新时是**滑动**而不是跳变。

```css
.progress { height:8px; border-radius:var(--r-full); background:var(--well); overflow:hidden; }
.progress > i { display:block; height:100%; width:var(--p,0%); border-radius:inherit; position:relative;
  background:linear-gradient(90deg,var(--gilt-2),var(--gilt-1));
  transition: width var(--t-slow) var(--ease-out), background-color var(--t-base); }
.progress.running > i::after { content:""; position:absolute; inset:0;
  background:linear-gradient(100deg, transparent 30%, rgba(255,255,255,.55) 50%, transparent 70%);
  transform:translateX(-100%); animation: sheen 1.8s ease-in-out infinite; }
.progress.done > i { background:var(--jade); }
.progress.failed > i { background:var(--crimson); }
@keyframes sheen { to { transform:translateX(100%); } }
```

### 5.4 书封 Cover

- 尺寸：列表 `44×62`，详情 `72×102`；圆角 `3px`（右侧）、`1px` 左侧，模拟书脊；`box-shadow: 0 1px 2px rgba(0,0,0,.18), 0 6px 14px -6px rgba(40,28,10,.35)`。
- **优先使用 EPUB 内的真实封面**（读取 OPF 中 `cover-image`，由后端提供 `GET /…/cover`；若后端暂不提供则仅用生成封面，不阻塞）。
- **兜底：确定性生成封面**。对书名做哈希，从 6 套雅致配色中选一套（底色 / 字色）：
  `#7B2D26/#F6E9D8` 酒红、`#1F4A3D/#E8F0E3` 松绿、`#1E2F4D/#E3E9F4` 海军蓝、`#B9852B/#2A1D05` 赭金、`#4A2C4A/#F1E4F1` 梅紫、`#3B4651/#E6EBEF` 板岩。封面显示标题首个单词（Display 衬线斜体，14px，居中），左侧 6% 宽度叠一道半透明高光条做"书脊"。
- 这一步让原本一排排枯燥的文件名变成**一整面书架**，是"惊艳感"的主要来源之一。

### 5.5 卡片

- 底 `--card`，`1px solid var(--line)`，`--r-lg`，`--shadow-1`。
- 可交互卡片悬停：边框变 `--line-strong`，`translateY(-1px)`，`--shadow-2`，`120ms`。
- 嵌套凹槽（统计条、dropzone、代码块）用 `--well` 且**不加边框**，避免"盒中盒"。

### 5.6 表单控件

- 输入框：高 `40px`，`--r-md`，1px `--line-strong`，底 `--card`；悬停边框加深；**聚焦**：边框 `--ink` + `0 0 0 3px color-mix(in srgb, var(--seal) 22%, transparent)` 外发光。
- 占位符 `--faint`；标签在输入框**上方**，`label` 字号、`--ink-2`；帮助文字在**下方**，`body-sm`、`--muted`。
- **下拉**不用原生裸控件：`appearance:none` + 自绘 `chevron-down` 图标 + 同输入框样式。
- **复选框 → 开关 Switch**：宽 `36×20`，关闭 `--line-strong` 轨道，开启 `--ink` 轨道，圆钮 `--card`，`transform: translateX(16px)`，`120ms`。开关右侧是标题（500）+ 一行说明（`--muted`）。
- **分段选择 Segmented**：用于并发数（见 §7.2）。
- **API Key 输入**：`mono` 字体，右侧「显示/隐藏」眼睛图标按钮。

### 5.7 其它

- **Toast**：右下角，`--ink` 底、`--paper` 字，`--r-lg`，`220ms` 上滑进入，3.2s 后淡出；用于"已复制""已保存""连通成功 · 412 ms"。
- **确认弹层 Popover**：删除/取消等破坏性操作，在按钮旁弹出小气泡 `确定删除「OpenRouter」？[取消] [删除]`，而不是 `alert()`。
- **空状态**：居中一枚大号线性书本图标（`48px`，`--faint`）+ Display 小标题 + 一行说明 + 主按钮。例如无任务时："书架还是空的 · 上传第一本 EPUB 开始翻译"。
- **Tooltip**：`--ink` 底、`12px`、延迟 300ms 出现，`120ms` 渐显。

---

## 6. 页面一：翻译任务（任务列表）

### 6.1 结构

```
overline  翻译工坊
display   翻译任务                                            [↻ 刷新]  [＋ 新建翻译]

┌ 进行中 ──────┐ ┌ 已完成 ──────┐ ┌ 累计翻译块 ──┐        ← 统计条（--well 底，无边框，3 等分）
│ 1            │ │ 2            │ │ 87           │
└──────────────┘ └──────────────┘ └──────────────┘

⟦ 全部 3 · 进行中 1 · 已完成 2 · 失败 0 ⟧                   ← 分段过滤器

┌────────────────────────────────────────────────────────────────────────┐
│ [封面]  How Economics Explains the World:        ● 翻译中   ▬▬▬▬▬░░ 77%   │
│  44×62  A Short History of                       章节翻译   33 / 43 块    │
│         Andrew Leigh · zh · OpenRouter           创建于 20:33   [查看] [⋯] │
└────────────────────────────────────────────────────────────────────────┘
┌────────────────────────────────────────────────────────────────────────┐
│ [封面]  Advice on Upskilling                      ✓ 已完成  ▬▬▬▬▬▬▬ 100%  │
│         Wei Zhi · zh · OpenRouter                 1 / 1 章  创建于 19:12    │
│                                                    [查看] [续译] [↓ 下载]   │
└────────────────────────────────────────────────────────────────────────┘
```

### 6.2 要点

- **表格 → 卡片行（task row）**：每行一张 `card-interactive`，行高约 `96px`，行间距 `12px`。整行可点击进入详情，行内按钮 `stopPropagation`。
- **左**：封面 + 书名（Display 衬线，2 行省略）+ 作者/目标语言/供应商旁注（`body-sm --muted`，以 `·` 分隔；模型名用 `mono` 12px，不再被拆成难看的三行）。
- **中**：状态徽章 + **阶段**。把后端原始 `chapters / done` 映射为中文并配微型步骤点：

  | 原值 | 显示 |
  |---|---|
  | `parsing` | 解析书籍 |
  | `chapters` | 章节翻译 |
  | `finalizing` | 收尾合并 |
  | `done` | 已完成 |

  阶段下方显示 4 个 `6px` 小点的步骤轨：已过 `--ink`、当前 `--gilt-2` 脉冲、未到 `--line-strong`。
- **右**：进度（§5.3）+ 创建时间（解决两条同名 `Advice on Upskilling` 无法区分的问题；`label --faint`，如 `今天 19:12`）。
- **操作区**：「查看」Secondary；进行中显示「取消」（Danger-ghost，位于 `⋯` 菜单内）；已完成显示「续译」Ghost + 「下载」Primary 图标按钮（带 tooltip `下载译本`）；`⋯` 菜单收纳「清除缓存」「取消」。
- **主角是进度**：进行中的行背景加一条 `2px` 金色顶边（`border-top-color: var(--gilt-2)`）并带极淡 `--gilt-soft` 渐变底，让人一眼在列表里找到"正在跑的"。
- **进入动画**：首屏行 stagger 上浮，`opacity 0→1` + `translateY(8px→0)`，每行延迟 `40ms`，最多 8 行，`220ms var(--ease-out)`。
- **刷新**：点击后图标旋转一圈（`480ms`）；列表轮询更新时只更新变化的数字与进度宽度，不整体重绘，避免闪烁。
- **完成瞬间**：某行从"翻译中"变为"已完成"时，徽章做一次 `scale(1.08)→1` 的回弹，进度条平滑填满并变翠玉色。

---

## 7. 页面二：新建翻译

### 7.1 结构：两栏，拖拽区是主角

```
overline  新建
display   新建批量翻译
body      支持一次上传多本书，按提交顺序排队；同一本书同一语言已有进行中任务时将拒绝重复提交。

┌ 7 列 ──────────────────────────────────┐  ┌ 5 列 · 粘性定位 ──────────────────┐
│  ┌ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ┐  │  │ 翻译设置                            │
│  │        [书本图标 48px]             │  │  │ 目标语言   [ 中文 (zh)        ⌄ ]   │
│  │   把 EPUB 文件拖到这里              │  │  │ 模型供应商 [ OpenRouter · …   ⌄ ]   │
│  │   或 [选择文件]                     │  │  │ 并发数     ⟦ 1 · 2 · 3推荐 · 4 ⟧     │
│  └ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ┘  │  │   越高越快、越吃额度……（随选项变化）  │
│                                        │  │ ───────────────────────────────── │
│  已选 2 本                              │  │ ◉ 翻译目录                          │
│  ┌[封面] Title… · 1.2 MB        [✕]┐   │  │ ○ 翻译图片  需支持视觉的模型         │
│  └[封面] Title… · 840 KB        [✕]┘   │  │ ◉ 断点续传  复用已校验块            │
│                                        │  │ ───────────────────────────────── │
│                                        │  │ [      开始翻译 · 2 本      ]        │
└────────────────────────────────────────┘  └────────────────────────────────────┘
```

### 7.2 要点

- **Dropzone**：`--well` 底、`2px dashed var(--line-strong)`、`--r-xl`、最小高度 `220px`。
  - 空闲：书本图标 + 主文案（`heading`）+ 副文案 + `选择文件` Secondary 按钮。
  - **拖入悬停**：边框变 `--ink` 实线、底变 `--gilt-soft`、图标上浮 `4px` 并轻微放大、文案变为「松开即可添加」。`120ms`。
  - **已添加文件**：Dropzone 收缩为一条紧凑虚线条（高 `72px`），下方出现**文件列表**——每行含生成封面缩略图、解析后的书名（§3.4）、文件大小（`mono`）、`✕` 移除按钮。新增文件以 `220ms` 上浮淡入，移除时高度折叠。
  - 非 `.epub` 文件：Dropzone 抖动一次（`translateX` ±4px，240ms）并出现 Toast「仅支持 .epub 文件」。
- **设置面板**：`position: sticky; top: 84px`，`card`，内边距 `24px`。
- **并发数 → 分段选择** `⟦ 1 · 2 · 3 · 4 ⟧`；`3` 上带一个 `推荐` 小标签（`--jade-soft`）。说明文字随选中项变化：
  - `1`：完全串行，术语最一致，速度最慢。
  - `2`：稳妥，适合被限流的免费额度。
  - `3`：推荐。章节/块并行，术语一致性靠后续波次收敛。
  - `4`：最快，更吃供应商额度，易触发限流。
- **三个开关**：翻译目录（默认开）、翻译图片（默认关；说明里写"需支持视觉的模型"，若当前供应商不支持则整行 `opacity:.5` 且不可点）、断点续传（默认开）。
- **主按钮**：`开始翻译 · 2 本`，文案里的数量实时变化；0 本时禁用并显示 `请先添加 EPUB`。点击后进入加载态，成功后路由到任务列表并 Toast「已加入队列」。
- **窄屏**：设置面板落到文件区下方，主按钮底部吸附（`position: sticky; bottom: 16px`）。

---

## 8. 页面三：供应商设置

### 8.1 结构：卡片取代表格；预设一键填充

```
overline  模型
display   供应商设置
body      Key 只保存在后端（~/.auto-epub/providers.json），页面上只显示掩码。设为默认只影响之后新建的批次，已排队任务钉住的供应商不变。

┌ 供应商卡 ──────────────────────────────────────────────────────────────┐
│ [OR]  OpenRouter  [默认]                              ● 连通正常 · 412 ms │
│       https://openrouter.ai/api/v1                                       │
│       ⟨meta/muse-ember-1.1:free⟩    Key  ••••••bfa7                      │
│                                          [测试连通性] [编辑] [删除]       │
└────────────────────────────────────────────────────────────────────────┘

新建供应商
快速预设：[OpenRouter] [DeepSeek] [StepFun] [SiliconFlow] [本地 Ollama]
┌ 表单（两列：名称｜模型名；Base URL 与 API Key 整行）┐
│ 名称  Base URL (OpenAI 兼容)  API Key [👁]  模型名   │
│                              [测试并保存]  [保存供应商] │
└────────────────────────────────────────────────────┘
```

### 8.2 要点

- **供应商卡**：左侧 `40×40` 圆角方块头像（首字母或品牌首两字，Display 衬线，底色取自 §5.4 的确定性配色）；名称 `heading` + 「默认」徽章（`--ink` 底、`--paper` 字、胶囊）。
- Base URL 用 `mono` 12.5px `--muted`；模型名用 `--well` 底的 mono chip；Key 掩码显示为 `••••••bfa7`（等宽，字距加宽）。
- **连通状态**：卡片右上角显示最近一次测试结果 `● 连通正常 · 412 ms`（翠玉）或 `● 连接失败 · 401`（绯红）。未测试显示 `○ 未测试`（`--faint`）。
- **测试连通性**（交互重点）：点击后按钮进入加载态 → 1–3 秒后卡片右上角状态**交叉淡入**到结果，并弹 Toast；成功时状态点做一次 `scale` 回弹。无需整页刷新。
- **删除**：Danger-ghost，点击在按钮旁弹 Popover 二次确认；若删除的是默认供应商，提示"将无默认供应商"。
- **设为默认**：卡片 `⋯` 或"默认"徽章的灰色版本可点。
- **新建表单**：
  - 顶部**预设芯片**（chip）：点一下自动填 Base URL 与建议名称（`OpenRouter → https://openrouter.ai/api/v1`、`DeepSeek → https://api.deepseek.com/v1`、`StepFun → https://api.stepfun.com/v1`、`SiliconFlow → https://api.siliconflow.cn/v1`、`本地 Ollama → http://127.0.0.1:11434/v1`），光标自动跳到 API Key。这是为用户省事的"成熟产品感"细节。
  - 按钮文案：`新建档案` → **`保存供应商`**；旁边加 Secondary 的 `测试并保存`。
  - 表单宽度限制在 `640px`，两列只用于"名称｜模型名"，其余整行，避免输入框之间的杂乱。
- **空状态**：无供应商时显示空状态卡 + 预设芯片，引导先添加一个。

---

## 9. 页面四：批次详情

这是最能"秀"的一页：把一堵日志墙变成**可读的指挥台**。

### 9.1 结构

```
‹ 返回任务列表
overline  批次详情
display   How Economics Explains the World       [● 已完成]
body      创建于 2026/12/11 20:33 · 目标语言 zh · OpenRouter（meta/muse-ember-1.1:free） · 共 1 本

┌ 英雄区（--card，--r-xl，内边距 32px）─────────────────────────────────────┐
│  [封面 72×102]   100%                    ┌─ 印章「译」盖章动画 ─┐          │
│                  display-xl · mono       └──────────────────────┘          │
│                  ▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬ (12px)                                  │
│   块 43 / 43     章节 27 / 27     并发 3     用时 6 分 12 秒    供应商 OpenRouter │
│   [ ↓ 下载译本 · zh.epub ]   [续译]   [清除缓存]                              │
└──────────────────────────────────────────────────────────────────────────┘

章节矩阵                                              ■ 完成 ■ 进行 ■ 等待 ■ 失败
▢▢▢▢▢▢▢▢▢▢▢▢▢▢▢▢▢▢▢▢▢▢▢▢▢▢▢   （27 个方块，悬停显示 "第 9 章 · 2/2 块"）

实时事件流  ● 已连接 / 已结束        [全部｜成功｜重试｜失败] [自动滚动 ◉] [复制]
┌ 控制台 ──────────────────────────────────────────────────────────────────┐
│ #355  chunk_started   章=10  块=0/1  第1次尝试                             │
│ #356  chapter_done    章节=8 结果=完成 通过块=2/2 原因=块级标签 92/92       │
└──────────────────────────────────────────────────────────────────────────┘

▸ 诊断日志尾巴（折叠）  75702f4b…_20261211_203538.log                [复制路径]
```

### 9.2 要点

- **英雄区**：左侧巨型百分比（`display-xl`、`mono`、墨黑）是页面视觉重心；其下 12px 进度条；右上角是**印章**。
  - **印章**：`72×72` 朱砂描边方形（`2px solid var(--seal)`、`--r-sm`、微旋转 `-8°`），内为 Display 衬线「译」`--seal`；**仅在状态变为已完成时出现**，动画：`scale(1.5)+opacity 0` → `scale(1)+opacity .92`，`360ms var(--ease-out)`，并伴随 1 次轻微 `translateY(2px)` 的"落章"回弹。刷新页面查看已完成任务时直接静态显示，不重复动画。
  - 数据条：5 个指标并排，数值 `mono-num` 16px、标签 `label --muted` 在上，之间用 1px `--line` 竖分隔线。
  - 按钮：`下载译本` 为 Primary（图标 + `下载译本 · zh.epub`，**不再把整条长文件名塞进按钮**，完整文件名放 tooltip）；`续译` Secondary；`清除缓存` Ghost（弹 Popover 确认）。
  - 多本书的批次：英雄区下方为每本书一张紧凑 `task row`（§6），英雄区显示批次总进度并写明"按各书块数加权"。
- **章节矩阵**（新增，价值极高）：每章一个 `16×16`、圆角 `4px` 的方块，`gap: 4px`，自动换行。
  - 等待：`--well` + 1px `--line`；进行中：`--gilt-1` 并脉冲（opacity .6↔1，1.2s）；完成：`--jade`；失败：`--crimson`。
  - 悬停：Tooltip `第 9 章 · 2/2 块 · 98 段`；点击：将控制台过滤到该章（`章=9`）并滚动。
  - 数据来自事件流里的 `chapter_done` / `chunk_started` / `chunk_attempt`，无需后端新增接口。
  - 新方块状态变更时 `120ms` 变色，完成方块做一次 `scale(1.25)→1` 的"点亮"。
- **控制台**（取代现在的文字墙）：
  - 容器 `--console` 底，`--r-xl`，顶部 `44px` 工具栏（`--console-2` 底、1px `--console-line` 下边线）：左侧标题 `实时事件流` + 连接状态胶囊（`● 已连接` 金色脉冲 / `已结束` 灰），右侧过滤分段 + 自动滚动开关 + 复制图标。
  - 内容区 `max-height: 420px`，自绘细滚动条（`scrollbar-width: thin; scrollbar-color: #3A3528 transparent`）。
  - **日志行结构化解析**（正则 `^#(\d+)\s+(\w+)\s+·\s+(.*)$`，原始文本保存在 `data-raw`，复制时输出原文）：
    `[序号 48px 右对齐 --console-dim] [事件名胶囊 132px] [键值对：键 --console-dim，值 --console-text]`
  - 事件名着色：`chunk_started` → `--log-info`；`chunk_attempt` 且 `状态=通过` → `--log-ok`；重试/失败 → `--log-gilt` / `--log-err`；`chapter_done` → `--log-gilt` 且字重 600。
  - 行高 `22px`；悬停整行 `rgba(255,255,255,.04)`；新行以 `160ms` 淡入。
  - 用户向上滚动后停止自动滚动，右下角出现浮动胶囊 `↓ 回到最新`。
  - 配色使用 `--console` 暖深色，而不是纯黑，消除刺眼的光晕。
- **诊断日志尾巴**：默认**折叠**为一行（图标 + `诊断日志尾巴` + 截断的文件名 + `复制路径`），展开使用同一控制台样式。避免页面被两个巨大黑框占满。
- **断开状态**：事件流关闭时，工具栏胶囊变灰「事件流已关闭 · 最近更新 20:40:32」（`mono`），不再有脉冲。

---

## 10. 动效规范

**原则**：克制、快、有重量。只做 `transform` 与 `opacity`（及颜色），**绝不动画 layout 属性**（`width` 仅用于进度条，且元素已 `contain: layout`）。

| 场景 | 动效 | 时长 / 曲线 |
|---|---|---|
| 按钮/行/导航悬停 | 背景色 + `translateY(-1px)` | `120ms var(--ease-snap)` |
| 按钮按下 | `scale(.98)` | `120ms` |
| 导航滑块 | `translateX` 平移到新项 | `220ms var(--ease-out)` |
| 页面切换 | View Transitions API 交叉淡入 + 内容 `translateY(6px→0)`；不支持则降级为直接切换 | `180ms` |
| 列表入场 | 上浮 + 淡入，每项 stagger `40ms`，上限 8 项 | `220ms var(--ease-out)` |
| 进度条前进 | `width` 平滑过渡 | `600ms var(--ease-out)` |
| 进度流光 | 白色高光 `translateX` 扫过（仅进行中） | `1.8s ease-in-out` 循环 |
| 进行中圆点 | 外环 `scale + opacity` 脉冲 | `1.6s` 循环 |
| 数字变化 | 数值 `tabular-nums`；百分比用 JS 做 `300ms` 数字插值（`requestAnimationFrame`） | `300ms` |
| 完成盖章 | `scale(1.5→1)` + 落章回弹（仅一次） | `360ms var(--ease-out)` |
| 章节方块点亮 | `scale(1.25→1)` + 变色 | `160ms` |
| 日志新行 | 淡入 | `160ms` |
| Toast | 上滑 + 淡入 / 淡出 | `220ms / 150ms` |
| Popover | `scale(.96→1)` + 淡入，origin 为触发点 | `150ms` |
| Dropzone 拖入 | 底色/边框/图标上浮 | `120ms` |

```css
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { animation-duration: .01ms !important; animation-iteration-count: 1 !important;
    transition-duration: .01ms !important; scroll-behavior: auto !important; }
  .progress.running > i::after, .dot-live::after { display: none; }
}
```

---

## 11. 落地顺序（按投入产出比）

先做前 5 步，观感就会发生质变。

1. **令牌 + 字体 + 全局样式**（§2、§3）：自托管字体、`:root` 变量、`body` 背景与纸张颗粒。→ 立刻告别"浏览器默认味"。
2. **顶栏与页脚**（§4）：印章 Logo、滑块导航、右侧供应商状态、安静的页脚。
3. **进度条 + 状态徽章 + 按钮**（§5.1–5.3）：这三个部件在四个页面反复出现，做好等于四页同时升级。
4. **任务列表卡片行 + 书名解析 + 生成封面**（§3.4、§5.4、§6）：最有"书架"感的一屏。
5. **批次详情的英雄区 + 控制台日志结构化**（§9）：把最丑的"黑框文字墙"变成最亮眼的一页。
6. 新建翻译两栏布局、Dropzone 状态、分段并发数、开关（§7）。
7. 供应商卡片 + 预设芯片 + 测试连通性交互（§8）。
8. 章节矩阵、完成盖章、View Transitions、深色主题、窄屏适配（§9–§10）。

---

## 12. 文案规范（Voice）

语气：沉静、精确、有用；不卖萌、不机器腔。动作标签用"动词 + 名词"。

| 现状 | 改为 |
|---|---|
| 新建档案 | **保存供应商** |
| 提交 / 确定 | 开始翻译 · 2 本 / 删除 / 保存 |
| 已收尾 · 章节 27/27 | 章节 27 / 27 已收尾（数字 `mono`） |
| 翻译已结束，事件流已关闭。最近更新于 20:40:32。 | 事件流已关闭 · 最近更新 `20:40:32` |
| 按各书块数加权的批次进度；关闭此页面不会停止正在进行的翻译。 | 批次进度（按各书块数加权）。关闭页面不会中断翻译。 |
| 下载译本（How Economics Explains the World_ A Short History of -- Andrew Leigh -- US, 2024(zh).epub） | 下载译本 · `zh.epub`（完整文件名放 tooltip） |
| 空列表 | 书架还是空的 · 上传第一本 EPUB 开始翻译 |

本机安全提示文案**保持原样**：`仅监听本机 127.0.0.1，无鉴权；请勿将端口转发到局域网或公网。` 以页脚安静状态行呈现，不做警告横幅。

---

## 13. 无障碍与质量门槛

- **对比度**：正文 ≥ 7:1；`--muted` 元信息 ≥ 4.5:1；金色**不得作文字色**，徽章文字使用 `--gilt-ink`。
- **状态不只靠颜色**：每个状态同时有文字 + 圆点形态/动效（脉冲 vs 静态）+ 图标。
- **键盘**：所有可点击元素可聚焦，焦点环 `2px --seal`；日志区域可聚焦并支持方向键滚动；分段选择实现为 `role="radiogroup"`，开关为 `role="switch"` + `aria-checked`。
- **实时区域**：进度与状态变化使用 `aria-live="polite"`（节流到每 2 秒一次）；日志容器 `role="log"`。
- **点击区域**：最小 `32×32`（触屏 `40×40`）。
- **颜色模式**：`prefers-color-scheme` 自动跟随，可选手动覆盖；控制台在两种主题下保持深色。
- **性能**：只动画 `transform/opacity`；日志超过 2000 行时仅保留最近 1000 行 DOM；SSE 事件 `requestAnimationFrame` 批量渲染。

### 验收清单（交付前逐项过）

- [ ] 四个页面均无裸露的浏览器默认按钮、下拉、复选框
- [ ] 全站只有一种主按钮样式，且每屏最多一个
- [ ] 任意数字更新时无水平抖动（`tabular-nums` 生效）
- [ ] 进行中的任务一眼可辨（金色顶边 + 流光 + 脉冲点）
- [ ] 书名为衬线体，原始文件名仅在 tooltip 中出现
- [ ] 日志已结构化着色，可过滤、可复制、可暂停滚动
- [ ] 完成态有且仅有一次盖章动画
- [ ] 开启"减少动态效果"后无任何循环动画
- [ ] 375px 宽度下无横向滚动条

---

## 14. 反模式（不要做）

- ✗ 紫蓝渐变 + 玻璃拟态 + 大面积发光——这是通用 AI 模板味，与"书籍工坊"气质相悖。
- ✗ 纯黑 `#000` 控制台或纯白 `#FFF` 页面底（刺眼，缺少温度）。
- ✗ 红色实心"删除"大按钮。危险操作要安静、需确认。
- ✗ 在进度条内部叠放文字。
- ✗ 为每个状态各发明一种颜色。全站仅 刷金 / 翠玉 / 绯红 / 灰 四种状态色。
- ✗ 动画 `width/height/top/left`（进度条除外）。
- ✗ 过度装饰：全站唯一允许的"庆祝"是完成时的盖章。
