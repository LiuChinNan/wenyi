# frontend 0.0.0.0绑定与iPad Safari重构（Parent）

## Goal

让说话人审校 Web UI 可从 iPad Safari 经 LAN / Tailscale 访问，并在 iPad 屏幕上可用：服务端绑 `0.0.0.0`（可选项），前端在 iPad 竖/横屏下无需横向滚动、核心审校闭环可完成。

## Background（已确认事实）

- `trans_novel/speech_web.py:927` 硬绑 `("127.0.0.1", port)`；`url` 按 `127.0.0.1` 组装；`cli.py:1427-1428` 以 `port=0` 调用，无 host 选项。
- `frontend/vite.config.ts:12-21` 无 `server.host`，proxy 指 `http://127.0.0.1:4569`；`frontend/src/api.ts` 全同源 `/api/*`。
- `frontend/src/App.tsx:306-509` 桌面优先：`w-56` 左 toolbar + `lg:grid-cols-[1fr_20rem]` 双列 + `max-h-[calc(100vh-12rem)]` 滚动区；`index.html:5` viewport 仅 `width=device-width, initial-scale=1.0`。
- 分支 my-v0.5.1，`webui_start.sh` 为 `pnpm build + trans-novel web All.epub` 两步。

## 子任务

- `09-20-bind-tailscale/`：绑定 0.0.0.0 与 Tailscale 支持（含 vite dev + Python serve + CLI）。
- `09-20-ipad-ui/`：iPad Safari 紧凑重构（含 viewport/触控/100vh/双面板折叠）。

## 跨子验收

- [ ] Mac 上起服务后，iPad Safari 经 Tailscale IP:port 打开可用（dialog 审校闭环走通）。
- [ ] 桌面 Chrome 回归：现有双面板布局与测试（`pnpm test/typecheck` + pytest web 相关）通过。
- [ ] 不改 `state/` JSON 契约与 `speech_web.py` API 语义，只改监听地址与前端布局。

## Out of scope

- 鉴权/HTTPS、多用户、公网暴露；Tailscale 本身的安装配置。
- 翻译管线、术语库语义、LLM 行为变更。

## Open questions（阻断 planning）

- Q1（安全默认）：已定案（2026-09-20）——默认 `127.0.0.1` + `--host 0.0.0.0` opt-in。
- Q2（RWD）：已定案（2026-09-20）——fluid-first RWD，复用 `lg` 单折叠点，`100vw` 禁用于宽度；iPhone 只保 baseline 无横滚。
