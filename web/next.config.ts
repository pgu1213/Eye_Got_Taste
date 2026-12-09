import type { NextConfig } from "next";

const API = process.env.EGT_API_ORIGIN ?? "http://127.0.0.1:8000";

const config: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  devIndicators: false,
  // 같은 출처에서 쿠키가 동작하도록 /api를 백엔드로 넘긴다
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API}/api/:path*` }];
  },
};

export default config;
