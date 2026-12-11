import type { ReactNode } from "react";

import { Header } from "@/components/Header";
import { ToastProvider } from "@/components/Toast";

// 自托管字体（DESIGN §3.1）：本机限域内不依赖任何 CDN，全部走包内文件。
// 拉丁/数字用品牌可变字体，中文衬线字形靠 unicode-range 切片按需加载。
import "@fontsource-variable/inter";
import "@fontsource-variable/newsreader";
import "@fontsource-variable/newsreader/wght-italic.css";
import "@fontsource-variable/jetbrains-mono";
import "./fonts/noto-serif-sc-600.css";
import "./globals.css";

export const metadata = {
  title: "EPUB 翻译器",
  description: "本地 EPUB 翻译工具 Web 界面（仅监听本机）",
};

// 首屏前按 localStorage 定主题，避免手动主题下闪白（§13）
const THEME_INIT_SCRIPT =
  "(function(){try{var t=localStorage.getItem('auto-epub-theme');if(t==='light'||t==='dark')document.documentElement.dataset.theme=t;}catch(e){}})();";

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="zh-CN" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body>
        <ToastProvider>
          <Header />
          <main className="container">{children}</main>
          <footer className="site-footer">
            <span className="dot-ok" aria-hidden="true" />
            仅监听本机 127.0.0.1，无鉴权；请勿将端口转发到局域网或公网。
          </footer>
        </ToastProvider>
      </body>
    </html>
  );
}
