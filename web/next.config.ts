import type { NextConfig } from "next";

// 浏览器经同源 rewrites 调后端：页面同源、无 CORS，后端端口不直达浏览器。
// AUTO_EPUB_API_URL 缺省指向本机 FastAPI 默认端口（6680），可用环境变量覆盖。
const apiUrl = process.env.AUTO_EPUB_API_URL ?? "http://127.0.0.1:6680";

const nextConfig: NextConfig = {
  // standalone 供 `python main.py web` 拉起预构建产物（见 docs/webui-feature.md）
  output: "standalone",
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
