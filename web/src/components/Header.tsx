"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Monitor, Moon, Sun } from "lucide-react";

import { api } from "@/lib/api";

const NAV_ITEMS = [
  { href: "/", label: "任务列表" },
  { href: "/batches/new", label: "新建翻译" },
  { href: "/settings/providers", label: "供应商设置" },
];

function activeNavIndex(pathname: string): number {
  if (pathname === "/batches/new") return 1;
  if (pathname.startsWith("/settings/providers")) return 2;
  return 0; // 列表页与批次详情页都点亮「任务列表」
}

type ThemeMode = "auto" | "light" | "dark";
const THEME_KEY = "auto-epub-theme";

function applyTheme(mode: ThemeMode) {
  const root = document.documentElement;
  if (mode === "auto") root.removeAttribute("data-theme");
  else root.dataset.theme = mode;
}

export interface ProviderTestRecord {
  ok: boolean;
  status: number | null;
  ts: number;
}

/** 最近连通性测试结果记在 sessionStorage，顶栏圆点据此变色（后端档案无此字段）。 */
export function saveProviderTest(id: string, record: ProviderTestRecord) {
  try {
    sessionStorage.setItem(`provider-test:${id}`, JSON.stringify(record));
  } catch {
    // sessionStorage 不可用时静默跳过（顶栏按未测处理）
  }
  // 通知顶栏立即刷新圆点（设置页与顶栏同页共存时无需等导航）
  try {
    window.dispatchEvent(new Event("auto-epub-provider-test"));
  } catch {
    // 非浏览器环境忽略
  }
}

export function loadProviderTest(id: string): ProviderTestRecord | null {
  try {
    const raw = sessionStorage.getItem(`provider-test:${id}`);
    return raw ? (JSON.parse(raw) as ProviderTestRecord) : null;
  } catch {
    return null;
  }
}

export function Header() {
  const pathname = usePathname() ?? "/";
  const [scrolled, setScrolled] = useState(false);
  const sentinelRef = useRef<HTMLDivElement>(null);
  const navRef = useRef<HTMLElement>(null);
  const itemRefs = useRef<Array<HTMLAnchorElement | null>>([]);
  const [track, setTrack] = useState<{ left: number; width: number } | null>(null);
  const [provider, setProvider] = useState<{ name: string; ok: boolean | null } | null>(null);
  const [theme, setTheme] = useState<ThemeMode>("auto");

  // 滚动后给顶栏加底线（IntersectionObserver 切 class，不监听 scroll，§4）
  useEffect(() => {
    const sentinel = sentinelRef.current;
    if (!sentinel) return;
    const io = new IntersectionObserver(([entry]) => setScrolled(!(entry?.isIntersecting ?? true)), {
      threshold: 0,
    });
    io.observe(sentinel);
    return () => io.disconnect();
  }, []);

  // 导航滑块位置（随当前页与容器尺寸变化平移）
  const activeIndex = activeNavIndex(pathname);
  useLayoutEffect(() => {
    const measure = () => {
      const el = itemRefs.current[activeIndex];
      if (el) setTrack({ left: el.offsetLeft, width: el.offsetWidth });
    };
    measure();
    const nav = navRef.current;
    if (!nav) return;
    const ro = new ResizeObserver(measure);
    ro.observe(nav);
    return () => ro.disconnect();
  }, [activeIndex, pathname]);

  // 右侧供应商状态：默认供应商名 + 最近测试圆点；页面切换时复查（从设置页回来可见新测试结果）
  const loadProvider = useCallback(async () => {
    try {
      const data = await api.listProviders();
      const active = data.providers.find((p) => p.is_active) ?? data.providers[0];
      if (!active) {
        setProvider({ name: "未配置供应商", ok: null });
        return;
      }
      const test = loadProviderTest(active.id);
      setProvider({ name: active.name, ok: test ? test.ok : null });
    } catch {
      setProvider(null); // 后端不可用时顶栏不显示状态（页面本身会报连不上）
    }
  }, []);

  useEffect(() => {
    void loadProvider();
  }, [loadProvider, pathname]);

  useEffect(() => {
    const onTestUpdated = () => void loadProvider();
    window.addEventListener("auto-epub-provider-test", onTestUpdated);
    return () => window.removeEventListener("auto-epub-provider-test", onTestUpdated);
  }, [loadProvider]);

  // 主题：auto 跟随系统 / light / dark 手动覆盖（§13）
  useEffect(() => {
    let saved: ThemeMode = "auto";
    try {
      const raw = localStorage.getItem(THEME_KEY);
      if (raw === "light" || raw === "dark") saved = raw;
    } catch {
      // 无 localStorage 时按 auto
    }
    setTheme(saved);
  }, []);

  const cycleTheme = () => {
    const next: ThemeMode = theme === "auto" ? "light" : theme === "light" ? "dark" : "auto";
    setTheme(next);
    applyTheme(next);
    try {
      if (next === "auto") localStorage.removeItem(THEME_KEY);
      else localStorage.setItem(THEME_KEY, next);
    } catch {
      // 无 localStorage 时仅本次生效
    }
  };

  return (
    <>
      <div ref={sentinelRef} style={{ height: 1 }} aria-hidden="true" />
      <header className={`site-header${scrolled ? " scrolled" : ""}`}>
        <div className="header-inner">
          <Link href="/" className="brand" aria-label="EPUB 翻译器 · 返回任务列表">
            <span className="brand-seal" aria-hidden="true">
              译
            </span>
            <span className="brand-name">EPUB 翻译器</span>
          </Link>

          <nav ref={navRef} className="header-nav seg" aria-label="主导航">
            {track && (
              <span
                className="seg-track"
                style={{ transform: `translateX(${track.left}px)`, width: track.width }}
                aria-hidden="true"
              />
            )}
            {NAV_ITEMS.map((item, i) => (
              <Link
                key={item.href}
                ref={(el) => {
                  itemRefs.current[i] = el;
                }}
                href={item.href}
                className="seg-item"
                aria-current={i === activeIndex ? "page" : undefined}
              >
                {item.label}
              </Link>
            ))}
          </nav>

          <button
            type="button"
            className="btn btn-ghost btn-icon theme-toggle"
            onClick={cycleTheme}
            aria-label={
              theme === "auto" ? "主题：跟随系统，点击切换为浅色" : theme === "light" ? "主题：浅色，点击切换为深色" : "主题：深色，点击切换为跟随系统"
            }
            title={theme === "auto" ? "主题：跟随系统" : theme === "light" ? "主题：浅色" : "主题：深色"}
          >
            {theme === "auto" ? (
              <Monitor size={16} strokeWidth={1.5} />
            ) : theme === "light" ? (
              <Sun size={16} strokeWidth={1.5} />
            ) : (
              <Moon size={16} strokeWidth={1.5} />
            )}
          </button>

          {provider && (
            <Link
              href="/settings/providers"
              className="provider-status"
              title="供应商设置"
              aria-label={`当前供应商 ${provider.name}，前往设置`}
            >
              {provider.ok === false ? (
                <span className="dot-bad" aria-hidden="true" />
              ) : (
                <span
                  className="dot-ok"
                  aria-hidden="true"
                  style={provider.ok == null && provider.name === "未配置供应商" ? { background: "var(--faint)" } : undefined}
                />
              )}
              <span className="provider-status-name">{provider.name}</span>
            </Link>
          )}
        </div>
      </header>
    </>
  );
}
