import { coverPalette, coverWord, parseBookName } from "@/lib/bookName";

/**
 * 确定性生成封面（DESIGN §5.4 兜底方案）：按书名哈希从六套配色中选一套，
 * 显示标题首个单词。后端暂无真实封面端点（且设计要求不改后端接口），
 * 因此真实封面只作为未来项，这里始终用生成封面。
 */
export function Cover({
  name,
  width = 44,
  height = 62,
  fontSize,
}: {
  /** 原始文件名或标题均可；.epub 后缀会被解析时剥掉 */
  name: string;
  width?: number;
  height?: number;
  fontSize?: number;
}) {
  const parsed = parseBookName(name);
  const palette = coverPalette(parsed.seed);
  const word = coverWord(parsed.title);
  const baseSize = fontSize ?? Math.max(10, Math.round(width * 0.32));
  // 首个单词必须完整放下（「Advice」在 44px 封面上按默认字号会被拆成两行）：
  // 按词长反推上限字号——拉丁字母约按 0.58em/字、汉字按 1em/字估宽。
  const perChar = /[\u2e80-\uffff]/.test(word) ? 1 : 0.58;
  const fitSize = Math.floor((width - 12) / Math.max(1, word.length) / perChar);
  const size = Math.max(8, Math.min(baseSize, fitSize || baseSize));
  return (
    <span
      className="cover"
      style={{ width, height, background: palette.bg, color: palette.fg }}
      aria-hidden="true"
    >
      <span className="cover-word" style={{ fontSize: size, lineHeight: 1.25 }}>
        {word}
      </span>
    </span>
  );
}

/** 供应商头像：确定性配色方块 + 名称首字符（DESIGN §8.2）。 */
export function ProviderAvatar({ name, size = 40 }: { name: string; size?: number }) {
  const palette = coverPalette(name);
  const initial = (name.trim()[0] ?? "?").toUpperCase();
  return (
    <span
      className="cover-avatar"
      style={{
        width: size,
        height: size,
        background: palette.bg,
        color: palette.fg,
        fontSize: Math.round(size * 0.45),
      }}
      aria-hidden="true"
    >
      {initial}
    </span>
  );
}
