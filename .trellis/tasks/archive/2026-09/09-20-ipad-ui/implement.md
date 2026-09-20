# Implement: iPad Safari UI紧凑重构

## Checklist（串行，@designer 单 lane，首版不动子组件内部）

1. `frontend/index.html`：viewport 加 `viewport-fit=cover`；加 `theme-color`；不改其他。
2. `frontend/src/index.css`：`100dvh` fallback（`min-height:100vh` + `@supports` 覆盖）；SaveBar 底部 `padding-bottom: max(0px, env(safe-area-inset-bottom))`；`(pointer:coarse)` 下主要按钮 `min-height:44px`；hover 装饰收进 `@media (hover:hover)`。
3. `frontend/src/App.tsx`：
   - 侧栏 `<1024` 收成顶栏（`lg:` 以下 `hidden` 侧栏 + 新增顶栏，复用 `handleRouteChange` + testid 不变）。
   - inspector `<1024` 变抽屉（state 复用 `previewChar/previewActive/focusedIndex`，默认收起，聚焦/点查展开）。
   - 滚动区 `max-h` 加 dvh 版；Feed 加 `min-w-0 overflow-x-clip`。
   - 文本输入类 `text-sm→text-[16px]`（仅输入框，防 focus zoom）；按钮加 `min-h-[44px]`。
4. 验证：`pnpm --dir frontend typecheck && pnpm --dir frontend test`；桌面 `≥1280` 目检；iPad 横/竖屏 + 地址栏收放 + SaveBar 可见 + 无横滚。

## 依赖（显式排序，非树位隐含）

- e2e 真机验证（iPad 经 Tailscale 打开）等待 `09-20-bind-tailscale` 完成；此前 UI 验收用桌面窄窗 + `pnpm test`。

## Validation

- `pnpm --dir frontend test` / `typecheck` 绿；`App.test.tsx` 既有断言不动。
- 真机/模拟：820（竖）单列 + 顶栏 + 抽屉；1194（横）双列无横滚；旋转 + 键盘弹起 SaveBar 可见。

## Rollback / Stop rule

- 逆序 revert：App.tsx → index.css → index.html。
- 若展开步数 +1 以上或桌面 diff 超 5 文件，回退到纯 CSS 密度补丁（stop rule 见 prd goudi）。
