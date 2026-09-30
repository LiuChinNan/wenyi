# 前端 A2UI 對齊＋upstream v1 規格評估（v1.0.1 實查）

## Goal

判定是否向 upstream v1.0.1（`d99d53b`）風格遷移；不同則只 cherry-pick。

## Findings（exp-1 實證）

- v1.0.1＝pnpm monorepo：apps/web＋apps/api＋packages/cli,core,shared-schema。
- web 棧：react-router＋react-query＋RHF/zod＋Tailwind＋CVA/clsx＋lucide＋sonner＋virtual＋dropzone；HSL tokens＋dark；typed client 由 OpenAPI 生成（3504 行）；Playwright e2e；**無 A2UI 類聲明式佈局契約**（骨架在 AppLayout/Navigation）。
- 後端：FastAPI＋Postgres，project 制 REST＋WS；glossary 模型（conflicts first-class）與我方（單書 sqlite＋keep/canonical＋NER fix 環）不同構。
- 我方獨有：A2UI SSOT、NER fix 環、subtype/extra 系統、R-18 管線——upstream 皆無對應物。

## Verdict

全量遷移＝replatform（換後端＋換 API＋換前端架構＋丟獨有資產），不推薦。可 cherry-pick：(a) OpenAPI 生成 typed client（b) HSL＋dark（c) Playwright review e2e。

## Verdict（2026-09-30 結案）

- upstream track 結案：v1.0.1 無 A2UI 類契約、後端模型不同構，全量遷移否決；cherry-pick 暫不取（無痛點對應）。
- term／character A2UI 詳細對齊改走本地 lane（待排期，不屬本 task）。

## Acceptance Criteria

- [x] 方向決議：結案
- [x] workaround：worktree 已清，無殘留
