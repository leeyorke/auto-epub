"use client";

/**
 * 开关（DESIGN §5.6）：36×20 轨道，开启为墨黑底，圆钮 translateX(16px)。
 * 语义 role="switch" + aria-checked；右侧标题（500）+ 一行说明（--muted）。
 */
export function SwitchRow({
  checked,
  onChange,
  title,
  desc,
  disabled = false,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  title: string;
  desc?: string;
  disabled?: boolean;
}) {
  return (
    <div className={`switch-row${disabled ? " disabled" : ""}`}>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={title}
        className="switch"
        disabled={disabled}
        onClick={() => onChange(!checked)}
      >
        <span className="switch-knob" aria-hidden="true" />
      </button>
      <div
        onClick={disabled ? undefined : () => onChange(!checked)}
        style={{ cursor: disabled ? "not-allowed" : "pointer" }}
      >
        <div className="switch-text-title">{title}</div>
        {desc && <div className="switch-text-desc">{desc}</div>}
      </div>
    </div>
  );
}
