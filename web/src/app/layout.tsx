import type { ReactNode } from "react";
import Link from "next/link";

import "./globals.css";

export const metadata = {
  title: "EPUB 翻译器",
  description: "本地 EPUB 翻译工具 Web 界面（仅监听本机）",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>
        <header className="site-header">
          <Link href="/" className="site-title">
            EPUB 翻译器
          </Link>
          <nav className="site-nav">
            <Link href="/">任务列表</Link>
            <Link href="/batches/new">新建翻译</Link>
            <Link href="/settings/providers">供应商设置</Link>
          </nav>
        </header>
        <main className="container">{children}</main>
        <footer className="site-footer">
          仅监听本机（127.0.0.1），无鉴权；请勿将端口转发到局域网或公网。关闭页面不会停止正在进行的翻译。
        </footer>
      </body>
    </html>
  );
}
