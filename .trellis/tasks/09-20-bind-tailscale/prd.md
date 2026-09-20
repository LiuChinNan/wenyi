# 绑定0.0.0.0与Tailscale支持

## Goal

`trans-novel web` 可监听 LAN/Tailscale 网卡，iPad Safari 经 `http://<tailscale-ip>:<port>` 直达；默认仍安全（127.0.0.1），显式 opt-in 才对外。

## 第一性原理

- 根本问题：Python 服务硬绑 loopback（`speech_web.py:927`），iPad 无本地进程可用 → 必须有非 loopback 监听。
- Tailscale 本质就是点对点 WireGuard 网卡（通常 `100.x.y.z`，接口名 `tailscale0/utun*`）：绑 `0.0.0.0` 即自动覆盖，无需 tailscale 专属代码；“支持 tailscale” = 绑定 + 打印可达 URL + 文档。
- 最小机制：`--host` 参数透传到 `ThreadingHTTPServer` + `open_browser` 只在 loopback 时自动开。

## Requirements

- R1：`web` 新增 `--host`（默认 `127.0.0.1`；传 `0.0.0.0` 对外）。`start_speech_web(..., host="127.0.0.1")` 签名扩展，`server.server_address` 组 URL。
- R2：`--host 0.0.0.0` 时控制台打印 LAN + Tailscale IPv4 候选 URL（`100.*` 优先标 Tailscale），端口为实际监听端口；`open_browser` 默认不开（非 loopback 无本地浏览器意义）。
- R3：`frontend/vite.config.ts` dev server 加 `host: "0.0.0.0"`（或 `true`），proxy target 可经 env 覆盖（默认仍 `127.0.0.1:4569`）。
- R4：`webui_start.sh` / docs 注明 Tailscale 访问步骤与安全提示（仅受信网络/Tailnet 开放；API 无鉴权）。
- R5：既有测试（`tests/test_speech_web.py`）回归：默认仍绑 127.0.0.1；新增 host 参数用例。
- R6（2026-09-20 主上追加：固定端口复用）：`--port` 默认 **4569**（与 vite proxy target 对齐，iPad 书签/Tailscale URL 重启不变）；被占用时 fail-fast（Exit 1 + 提示换 `--port`），不自动另找端口。

## Acceptance Criteria

- [ ] `uv run trans-novel web All.epub --host 0.0.0.0` 启动后本机 `ss/lsof` 见 `*:port`，`curl http://<本机LAN ip>:port/api/v1/book` 通。
- [ ] Tailscale up 的 Mac 上控制台打印出 `100.x` URL，iPad Safari 可开。
- [ ] 默认（无 `--host`）行为不变：仅 `127.0.0.1`，回归测试过。
- [ ] `pnpm --dir frontend dev -- --host`（或配置后）iPad 可直连 dev server 调试。

## Out of scope

- 鉴权/token、HTTPS/TLS、UPnP/公网；tailscaled 安装与 ACL 配置。
- 改 API 语义、state 契约。

## Decision（2026-09-20 主上定案）

- 默认监听 `127.0.0.1`；`--host 0.0.0.0` opt-in 对外。理由：API 无鉴权可写库，默认对外即局域网任意设备可写。

## Open questions

- 无（Q1 已定案，见上）。
