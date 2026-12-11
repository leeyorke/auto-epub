"use client";

import { useLayoutEffect, useRef, useState } from "react";

export interface SegmentOption<T extends string = string> {
  value: T;
  label: string;
  /** 数字遥测（mono 小字，如计数） */
  count?: number;
  /** 选项上角小徽章（如并发数 3 的「推荐」） */
  badge?: string;
}

/**
 * 分段选择（DESIGN §5.6/§4）：--well 容器 + --card 滑块，切换时滑块用
 * transform 平移到新位置（220ms），而非各项各自变色。
 * 语义为 radiogroup/radio；键盘左右箭头切换由浏览器按钮 tab 序承担（逐个可聚焦）。
 */
export function Segmented<T extends string>({
  options,
  value,
  onChange,
  ariaLabel,
  className = "",
}: {
  options: SegmentOption<T>[];
  value: T;
  onChange: (value: T) => void;
  ariaLabel?: string;
  className?: string;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const itemRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const [track, setTrack] = useState<{ left: number; width: number } | null>(null);

  useLayoutEffect(() => {
    const measure = () => {
      const idx = options.findIndex((o) => o.value === value);
      const el = itemRefs.current[idx];
      if (el) setTrack({ left: el.offsetLeft, width: el.offsetWidth });
    };
    measure();
    const container = containerRef.current;
    if (!container) return;
    const ro = new ResizeObserver(measure);
    ro.observe(container);
    return () => ro.disconnect();
  }, [options, value]);

  return (
    <div ref={containerRef} className={`seg ${className}`} role="radiogroup" aria-label={ariaLabel}>
      {track && (
        <span
          className="seg-track"
          style={{ transform: `translateX(${track.left}px)`, width: track.width }}
          aria-hidden="true"
        />
      )}
      {options.map((opt, i) => (
        <button
          key={opt.value}
          ref={(el) => {
            itemRefs.current[i] = el;
          }}
          type="button"
          role="radio"
          aria-checked={opt.value === value}
          className="seg-item"
          onClick={() => onChange(opt.value)}
        >
          {opt.label}
          {opt.badge && <span className="badge badge-recommend">{opt.badge}</span>}
          {opt.count != null && <span className="seg-count">{opt.count}</span>}
        </button>
      ))}
    </div>
  );
}
