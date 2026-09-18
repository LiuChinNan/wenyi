import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 构建产物写入包内 trans_novel/web_static/，随 Python 包发布，
// 供 `speech web` 服务同源提供。开发模式可 `vite` 起 dev server。
export default defineConfig({
  plugins: [react()],
  build: {
    outDir: "../trans_novel/web_static",
    emptyOutDir: true,
  },
  server: {
    port: 4567,
    proxy: {
      // 开发模式下 /api 代理到本地 Python 服务（需先 `speech web --no-browser` 起服务）
      "/api": {
        target: "http://127.0.0.1:4569",
        changeOrigin: true,
      },
    },
  },
});
