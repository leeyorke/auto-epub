// 书名解析（DESIGN §3.4）：把原始文件名拆成 标题 / 作者 / 出版信息 三层展示。
// 纯前端表现层：后端 display_name（上传文件名）不变，完整原文放 title 属性。

export interface ParsedBookName {
  /** Display 衬线展示的标题（已把 `_ ` 还原为 `: `） */
  title: string;
  /** 作者段（` -- ` 切分后的第二段），没有则 null */
  author: string | null;
  /** 出版信息等其余段（第三段起以 ` · ` 连接），没有则 null */
  meta: string | null;
  /** 去掉 `.epub` 后的完整 stem（tooltip / 复制路径用） */
  stem: string;
  /** 生成封面哈希用（按标题做确定性配色） */
  seed: string;
}

export function parseBookName(displayName: string): ParsedBookName {
  const stem = displayName.replace(/\.epub$/i, "");
  const parts = stem.split(" -- ").map((s) => s.trim()).filter(Boolean);
  const rawTitle = parts[0] ?? stem;
  // Calibre 常把冒号替换成下划线：`_ ` → `: `
  const title = rawTitle.replace(/_ /g, ": ");
  return {
    title,
    author: parts[1] ?? null,
    meta: parts.length > 2 ? parts.slice(2).join(" · ") : null,
    stem,
    seed: title,
  };
}

/** 标题的第一个单词（英文按空格取首词；中文整段取前 6 字，避免封面溢出）。 */
export function coverWord(title: string): string {
  const trimmed = title.trim();
  if (!trimmed) return "EPUB";
  if (/^[A-Za-z0-9]/.test(trimmed)) {
    return trimmed.split(/\s+/)[0] ?? trimmed;
  }
  return trimmed.slice(0, 6);
}

/* 确定性生成封面配色（DESIGN §5.4 六套雅致配色：底色 / 字色） */
const COVER_PALETTES: Array<{ bg: string; fg: string }> = [
  { bg: "#7B2D26", fg: "#F6E9D8" }, // 酒红
  { bg: "#1F4A3D", fg: "#E8F0E3" }, // 松绿
  { bg: "#1E2F4D", fg: "#E3E9F4" }, // 海军蓝
  { bg: "#B9852B", fg: "#2A1D05" }, // 赭金
  { bg: "#4A2C4A", fg: "#F1E4F1" }, // 梅紫
  { bg: "#3B4651", fg: "#E6EBEF" }, // 板岩
];

export function coverPalette(seed: string): { bg: string; fg: string } {
  let hash = 0;
  for (let i = 0; i < seed.length; i++) {
    hash = (hash * 31 + seed.charCodeAt(i)) | 0;
  }
  const idx = Math.abs(hash) % COVER_PALETTES.length;
  return COVER_PALETTES[idx] ?? COVER_PALETTES[0];
}
