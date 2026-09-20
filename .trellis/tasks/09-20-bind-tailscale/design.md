# Design: 绑定0.0.0.0与Tailscale支持

## 边界

- 改：`trans_novel/speech_web.py:start_speech_web` 加 `host` 参数（默认 `127.0.0.1`）；`trans_novel/cli.py:web` 加 `--host` 透传；`frontend/vite.config.ts` 加 `server.host` + proxy env 覆盖；`webui_start.sh`/docs 说明。
- 不改：API 路由/语义、state 契约、鉴权模型（仍无鉴权，仅靠 bind 默认 + Tailnet 边界）。

## 契约

- `start_speech_web(store, static_dir, port=0, host="127.0.0.1", open_browser=True, refiner=None)`；URL 按实际 `server.server_address` 组装（host 为 `0.0.0.0` 时显示用出站 IP 候选，而非字面 `0.0.0.0`）。
- CLI：`trans-novel web INPUT [--host 127.0.0.1|0.0.0.0] [--port 4569] [--no-browser]`；非 loopback 时默认不开浏览器（`open_browser = not no_browser and host in ("127.0.0.1","localhost")`）。
- 端口固定复用：默认 4569（`speech_web.DEFAULT_WEB_PORT`，与 vite proxy 对齐）；占用 fail-fast（Exit 1 + 提示换 `--port`），不自动另找。cli decorator 默认值用字面量（def 时求值，函数内懒 import 来不及）。
- 候选 URL：枚举本机 IPv4（含 `100.*` Tailscale 优先标注），只打印、不绑定额外逻辑；无 tailscale 时退化为 LAN 列表。

## 数据流

`cli.web --host` → `start_speech_web(host)` → `ThreadingHTTPServer((host, port))` → 打印 `url` + 候选 LAN/Tailscale URLs → `serve_forever`。

## Trade-off

- 默认 `127.0.0.1`（推荐）：零安全回归，Tailscale 用户多一个 flag；默认 `0.0.0.0` 则局域网任意设备可写 glossary/speaker（API 无鉴权）——否决，除非用户明确要。
- 不做 tailscale 专属 socket 逻辑：`0.0.0.0` 已覆盖 `tailscale0`；专属代码只增维护面。

## 兼容/回滚

- 默认行为 byte-identical（既有测试只验默认）；回滚即去掉 `--host`（2 文件）。
- 风险文件：`speech_web.py:907-931`、`cli.py:1388-1437`。
