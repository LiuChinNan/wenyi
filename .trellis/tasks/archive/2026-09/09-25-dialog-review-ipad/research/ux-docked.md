# iPad 对话审查：停靠式双栏 UX 方案

## 结论

**GO — 删除底部抽屉，`md`（768px）起把角色检查器固定在同一个审查根面板内。** [INFERRED, HIGH] 现有 `1024px` 分界使 768px/834px 的 iPad 竖屏进入全屏模态抽屉；代码和尺寸证据见 `frontend-map.md:51-69`。`lg` 会保留这个失败路径，故不应采用。[KNOWN, HIGH]

### 格局判断与可落地边界

- **要杀掉的概念：** 「角色信息必须临时弹出」；它把一份校对上下文拆成两个互相遮挡的视图。[INFERRED, HIGH]
- **保留：** 一个 `CharacterInspector` 实例、现有角色聚焦联动、现有 `SaveBar`。[KNOWN, HIGH]
- **首个最小改动：** 对话路由只渲染一个 `.dialog-review-root`；其中始终同时渲染 feed 与 inspector。删除 fixed backdrop、`role="dialog"`、`aria-modal` 和抽屉开关态。检查器改成 `role="region" aria-label="角色检视"`。[INFERRED, HIGH]
- **本次不做：** 角色字段重排、可拖拽分栏、记忆栏宽、重写 `CharacterInspector`；这些不验证「读对话时能一直看角色资料」。[INFERRED, HIGH]
- **止损规则：** 若 768px 竖屏真机下 inspector 不能在不水平缩放情况下容纳 44px 控件，保留 `md` 停靠目标，但将 inspector 最小宽度由 `14rem` 降为 `13rem`，不退回抽屉。[INFERRED, MED]

## 布局合约

### 视口预算

用户给出的「根 <=80vh、工具区 <=30vh、主区 <=70vh」不可直接相加为 100vh 后再加保存栏。采用**根面板 80dvh 总预算**，其内部分配，不把上限相加：

| 区域 | 块轴上限 | 滚动所有权 | 说明 |
|---|---:|---|---|
| 审查根 `.dialog-review-root` | `min(80dvh, 100dvh - safe-area - 1rem)` | 不滚动 | 整个工作台保持可见，不与页面争夺垂直滚动。[INFERRED, HIGH] |
| 工具栏 + filter + bulk | `<=30dvh`，且被根预算约束 | `overflow-y-auto` | 工具变长时仅此区滚动。|
| 主分栏 `.dialog-review-main` | `<=70dvh`，且为根内剩余空间 | 不滚动 | 根为 80dvh，因此主区还会自然给保存栏和工具区让位。|
| Dialog grid | `<=70vw` / `<=70dvh` | `overflow-auto` | 横纵均自己滚动。|
| Character inspector | `<=30vw` / `<=70dvh` | `overflow-auto` | 右栏独立滚动，不推走 feed。|
| SaveBar | 内容高度 + bottom safe area | 不滚动 | 位于根内末行，永远不被主区覆盖。|

`100dvh` 是主值，`100vh` 是 CSS 先声明的回退；根与内部 pane 同时切换，不能只给 shell 切换。[KNOWN, HIGH] 现有实现已使用此渐进增强模式，但 drawer 和 feed 仍以固定减法计算高度，见 `frontend/src/index.css:15-37,62-74`。[KNOWN, HIGH]

### UML / 布局图

```mermaid
classDiagram
  direction LR
  class App {
    +dialog route
    +SpeechReview state
  }
  class DialogReviewRoot {
    <<region>>
    max-block: 80dvh
    display: flex column
  }
  class ReviewTools {
    <<toolbar>>
    max-block: 30dvh
    overflow-y: auto
  }
  class DialogReviewMain {
    <<group>>
    max-block: 70dvh
    display: grid 70% / 30%
  }
  class SegmentFeed {
    <<region>>
    overflow: auto
    max: 70vw x 70dvh
  }
  class CharacterInspector {
    <<region>>
    overflow: auto
    max: 30vw x 70dvh
  }
  class SaveBar {
    <<status>>
    safe-bottom padding
  }
  App *-- DialogReviewRoot
  DialogReviewRoot *-- ReviewTools
  DialogReviewRoot *-- DialogReviewMain
  DialogReviewMain *-- SegmentFeed
  DialogReviewMain *-- CharacterInspector
  DialogReviewRoot *-- SaveBar
  SegmentFeed --> CharacterInspector : focus updates character
```

## A2UI JSON

```json
{
  "component": "DialogReviewRoot",
  "role": "region",
  "label": "对话审查工作台",
  "layout": {
    "direction": "column",
    "maxBlockSize": "min(80dvh, calc(100dvh - env(safe-area-inset-top, 0px) - env(safe-area-inset-bottom, 0px) - 1rem))",
    "fallbackMaxBlockSize": "min(80vh, calc(100vh - env(safe-area-inset-top, 0px) - env(safe-area-inset-bottom, 0px) - 1rem))",
    "overflow": "hidden",
    "safeArea": ["top", "right", "bottom", "left"]
  },
  "children": [
    {
      "component": "ReviewTools",
      "role": "toolbar",
      "contains": ["chapter-select", "batch-confirm", "FilterBar", "BulkAssignBar"],
      "maxBlockSize": "30dvh",
      "overflowY": "auto",
      "touchTarget": "44px"
    },
    {
      "component": "DialogReviewMain",
      "role": "group",
      "label": "对话与角色资料",
      "maxBlockSize": "70dvh",
      "layout": {
        "atMinWidth": "768px",
        "columns": ["minmax(0, 1fr)", "minmax(14rem, 30vw)"],
        "gap": "1rem"
      },
      "children": [
        {
          "component": "SegmentFeed",
          "role": "region",
          "label": "对话段",
          "maxInlineSize": "70vw",
          "maxBlockSize": "70dvh",
          "overflow": "auto"
        },
        {
          "component": "CharacterInspector",
          "role": "region",
          "label": "角色检视",
          "maxInlineSize": "30vw",
          "maxBlockSize": "70dvh",
          "overflow": "auto",
          "modal": false
        }
      ]
    },
    {
      "component": "SaveBar",
      "role": "status",
      "live": "polite",
      "paddingBlockEnd": "max(0px, env(safe-area-inset-bottom, 0px))"
    }
  ]
}
```

## UX 理由

1. **阅读流不断裂。** Feed 与角色资料同时在眼前；聚焦一条对话只更新右栏内容，不覆盖原文，也不要求关闭后重新定位。[INFERRED, HIGH]
2. **触控 Safari 更稳定。** 固定遮罩和 `aria-modal` 会遮断用户要比对的对象；停靠栏没有 backdrop、没有焦点困在弹窗、也不依赖从底部可见区域推算 drawer 高度。[KNOWN, HIGH] 当前抽屉确为 fixed 全屏层和模态语义，见 `App.tsx:545-579`。
3. **双滚动面明确。** 工具、对话、角色资料各只滚自己的内容；SaveBar 不随任一内容滚走。[INFERRED, HIGH]
4. **触控命中不回退。** 保留现有 coarse-pointer 的全局 `44px` 最小高度与文本输入 `16px`，覆盖右栏 controls，避免 iOS 自动缩放。[KNOWN, HIGH] 规则存在于 `index.css:76-94`。

## 对抗性检查

| 失败模式 | 实例 / 证据 | 缓解 | 验证与失败信号 |
|---|---|---|---|
| 10.2 吋竖屏 768px 把栏挤窄 | 逻辑宽 768px 是已记录实机目标尺寸，见 `frontend-map.md:57-62`。[KNOWN, HIGH] | 从 `md` 开栏；列定义为 `minmax(0,1fr) minmax(14rem,30vw)`。右栏至多 230.4px，左栏保留约 522px（减 1rem gap）。[COMPUTED, HIGH] | Safari 768px 宽：右栏无横向溢出、feed 宽 >= 522px；若右栏控件横溢则触发止损规则。 |
| Safari 不支持 `dvh` | 旧 Safari 存在此环境差异；现有代码已有 `@supports` 回退模式。[KNOWN, MED] | 默认全部高度写 `vh`，同一选择器在 `@supports (height: 100dvh)` 覆盖为 `dvh`。不只覆盖 shell。 | 在禁用 `dvh` 的模拟器：根仍 <=80vh，三个滚动区可达最后一项。 |
| 软键盘改变可视高度 | iPad 表单输入会缩小动态 viewport；这是待验证假设，当前未提供真实语料或复现。[INFERRED, LOW] | `dvh` 重算根高度；每个 pane `min-h-0`，工具区与 main 不用 JS 固定像素高度。 | 真实 iPad 聚焦过滤输入：SaveBar 仍可见或可通过根外页面滚动抵达；若 pane 内容被不可达裁切，暂停并记录截图。 |

## 具体 Tailwind / CSS 增量（仅类与选择器，不是完整重写）

### `App.tsx` 结构目标

1. 以单一根容器包住现有 header、`FilterBar`、`BulkAssignBar`、grid 与 `SaveBar`：
   ```txt
   dialog-review-root flex min-h-0 max-h-[80vh] flex-col overflow-hidden
   supports-[height:100dvh]:max-h-[80dvh]
   ```
2. header/filter/bulk 的外层改为：
   ```txt
   dialog-review-tools min-h-0 max-h-[30vh] shrink-0 overflow-y-auto
   supports-[height:100dvh]:max-h-[30dvh]
   ```
3. 现有第 460 行 grid 改为：
   ```txt
   dialog-review-main grid min-h-0 max-h-[70vh] flex-1 gap-4
   md:grid-cols-[minmax(0,1fr)_minmax(14rem,30vw)]
   supports-[height:100dvh]:max-h-[70dvh]
   ```
   `md` 是推荐断点：768px 即 iPad 10.2 吋竖屏，而 `lg`=1024px 正是现有错误分界。[KNOWN, HIGH]
4. feed pane 从 `app-segment-scroll ... overflow-x-clip overflow-y-auto` 改为：
   ```txt
   dialog-segment-pane min-h-0 max-h-[70vh] min-w-0 max-w-[70vw]
   overflow-auto rounded border border-ink/10
   supports-[height:100dvh]:max-h-[70dvh]
   ```
5. inspector 不再由 `isDesktop` 或 `inspectorOpen` 决定；同一 grid 内的外层使用：
   ```txt
   dialog-inspector-pane min-h-0 max-h-[70vh] min-w-0 max-w-[30vw]
   overflow-auto rounded border border-ink/10 bg-paper
   supports-[height:100dvh]:max-h-[70dvh]
   ```
   在 `<md` 以 `col-span-full` 放到 feed 下方，仍属同一根面板且非模态。
6. 保存栏保留 `app-safe-bottom`，外层增加 `shrink-0 border-t border-ink/15 bg-paper`；不要把它放在可滚动 main 内。

### `index.css` 选择器替换

```css
/* 先写 vh 回退；dvh 在 supports 内整组覆盖。 */
.dialog-review-root {
  max-block-size: min(80vh, calc(100vh - env(safe-area-inset-top, 0px) - env(safe-area-inset-bottom, 0px) - 1rem));
  padding-inline: env(safe-area-inset-left, 0px) env(safe-area-inset-right, 0px);
}

@supports (height: 100dvh) {
  .dialog-review-root {
    max-block-size: min(80dvh, calc(100dvh - env(safe-area-inset-top, 0px) - env(safe-area-inset-bottom, 0px) - 1rem));
  }
}
```

删除 `.app-inspector-drawer` 及其 `@supports` 覆盖；删除 `fixed inset-0 z-30 bg-ink/20`、backdrop click 和 `aria-modal`。[INFERRED, HIGH] 保留 `.app-safe-bottom`、`.app-mobile-topbar` 和 coarse-pointer 规则。

## 首个证明点

在 Safari Responsive Design Mode 与一台 iPad 真机，测试 768×1024、1024×768、834×1194：聚焦任一对话后，不出现遮罩；feed 与 inspector 均可独立滚到末项；44px controls 可点；地址栏展开/收起、聚焦过滤输入后 root 未超过可视区域。[INFERRED, HIGH]
