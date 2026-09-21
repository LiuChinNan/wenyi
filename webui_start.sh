# 本地 Web UI 启动脚本
# 构建前端静态资产 + 启动审校服务
#
# Tailscale 访问步骤（iPad Safari 经 http://<tailscale-ip>:<port> 直达）：
#   1. Mac 上 `tailscale up` 确保 Tailscale 已连接（接口 tailscale0 / utun*）
#   2. `uv run trans-novel web All.epub --host 0.0.0.0` 启动服务
#   3. 控制台打印 Tailscale 候选 URL（100.x），iPad Safari 打开该 URL 即可
#
# 安全提示：API 无鉴权，仅对受信网络/Tailnet 开放；默认（无 --host）仍仅 loopback。
corepack pnpm@9.15.4 --dir frontend build
#API_KEY=xxx uv run trans-novel web --host 0.0.0.0 All.epub
API_KEY=xxx uv run trans-novel web All.epub
