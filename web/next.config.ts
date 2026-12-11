import type { NextConfig } from "next";

// 浏览器经同源 rewrites 调后端：页面同源、无 CORS，后端端口不直达浏览器。
// AUTO_EPUB_API_URL 缺省指向本机 FastAPI 默认端口（6680），可用环境变量覆盖。
const apiUrl = process.env.AUTO_EPUB_API_URL ?? "http://127.0.0.1:6680";

const nextConfig: NextConfig = {
  // standalone 供 `python main.py web` 拉起预构建产物（见 docs/webui-feature.md）
  output: "standalone",
  experimental: {
    // Next rewrites 代理默认只转发前 10MB 请求体（middlewareClientMaxBodySize），
    // 超出部分被截断，代理等不到完整请求 -> socket hang up -> 30 秒后 500：
    // 实测 >10MB 的 EPUB 经 3496 上传必失败、直连后端 201（2026-12-11 定案）。
    // 与后端 MAX_UPLOAD_BYTES（200MB）对齐；改这里必须同步改后端常量。
    middlewareClientMaxBodySize: "200mb",
  },
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${apiUrl}/api/:path*`,
      },
    ];
  },
};

export default nextConfig;
