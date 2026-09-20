import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 构建产物写入包内 trans_novel/web_static/，随 Python 包发布，
// 供 `web` 服务同源提供。开发模式可 `vite` 起 dev server。
export default defineConfig({
  plugins: [react()],
  build: {
    outDir: "../trans_novel/web_static",
    emptyOutDir: true,
  },
  server: {
    host: "0.0.0.0",
    port: 4567,
    proxy: {
      // 开发模式下 /api 代理到本地 Python 服务（需先 `web --no-browser` 起服务）
      // target 可经 VITE_API_PROXY 环境变量覆盖（默认 127.0.0.1:4569）
      "/api": {
        target: process.env.VITE_API_PROXY ?? "http://127.0.0.1:4569",
        changeOrigin: true,
      },
    },
  },
});
