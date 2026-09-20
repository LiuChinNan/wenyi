# Implement: 绑定0.0.0.0与Tailscale支持

## Checklist（串行，单 agent）

1. `speech_web.py`：`start_speech_web` 加 `host="127.0.0.1"`；`ThreadingHTTPServer((host, port))`；URL 组装用实际地址；非 `0.0.0.0` 时行为不变。
2. 候选 URL 打印函数（纯函数，可测）：枚举本机 IPv4，`100.*` 标 `tailscale`；`cli.web` 在 `--host 0.0.0.0` 时打印。
3. `cli.py:web`：加 `--host` option（默认 `127.0.0.1`，help 注安全提示）；加 `--port`（默认 4569 字面量，见 design）；`open_browser` 仅 loopback 默认开；`start_speech_web` 包 OSError → Exit 1 + 换 `--port` 提示；打印候选 URLs。
4. `frontend/vite.config.ts`：`server.host: "0.0.0.0"`；proxy target 改 `process.env.VITE_API_PROXY ?? "http://127.0.0.1:4569"`。
5. 测试：默认绑定仍 `127.0.0.1`（既有 `tests/test_speech_web.py` 回归）；新增 host 参数透传用例（fake store，不起真网）。
6. 文档：`webui_start.sh` 注释 + docs（如有 web 章节）加 Tailscale 访问 3 步 + 安全警告。

## Validation

- `uv run ruff check trans_novel/speech_web.py trans_novel/cli.py`
- `uv run pytest tests/test_speech_web.py -q`
- 手动：`--host 0.0.0.0` 后 `curl http://<LAN-ip>:port/api/v1/book` 通；默认无 flag 仍仅 loopback。
- `pnpm --dir frontend typecheck`（实际脚本名以 package.json 为准：`typecheck`）。

## Rollback

- 按文件回退：`speech_web.py` → `cli.py` → `vite.config.ts`；每步可独立 revert。
- Q1 未决前不动默认值：实现按默认 `127.0.0.1` 写，Q1 若选 `0.0.0.0` 默认只需改一处 default + help 文案。
