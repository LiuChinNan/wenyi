# Thinking Guides

> **Purpose**: Expand your thinking to catch things you might not have considered.

---

## Why Thinking Guides?

**Most bugs and tech debt come from "didn't think of that"**, not from lack of skill:

- Didn't think about what happens at layer boundaries → cross-layer bugs
- Didn't think about code patterns repeating → duplicated code everywhere
- Didn't think about edge cases → runtime errors
- Didn't think about future maintainers → unreadable code

These guides help you **ask the right questions before coding**.

---

## Available Guides

| Guide | Purpose | When to Use |
|-------|---------|-------------|
| [Code Reuse Thinking Guide](./code-reuse-thinking-guide.md) | Identify patterns and reduce duplication | When you notice repeated patterns |
| [Cross-Layer Thinking Guide](./cross-layer-thinking-guide.md) | Think through data flow across layers | Features spanning multiple layers |
| [High-Entropy Writing & 語言認知學 Review](./high-entropy-review-guide.md) | 契約文件寫作基準（主上原話 verbatim + 決策軌跡 + 否決軌跡）+ E1-E6 六維 review 準則 | 寫/改任何 PRD/DESIGN/implement/spec；主上要求「過語言認知學 review」時 |
| [Sub-Agent Reconciliation](./subagent-reconciliation.md) | 子代理空結果 ≠ 沒做事；先對帳工作樹再驗證 | 任何預期改檔的子代理任務結束後 |
| [Test Isolation](./test-isolation.md) | mock stdlib 測試容忍無關平台探測，勿斷言從未被呼叫 | 硬化 mock stdlib 的測試、隔離紅/全套件綠 |
| [State-Field Re-entry](./state-field-reentry-thinking-guide.md) | 狀態欄位必須有「重入閘」；三種靜默空跑形態、八項 checklist、RED 驗證要求 | 新增/修改任何 status、digest、fingerprint 欄位；或發現某命令「回報成功但 0 請求」 |

---

## Quick Reference: Thinking Triggers

### When to Think About Cross-Layer Issues

- [ ] Feature touches 3+ layers (API, Service, Component, Database)
- [ ] Data format changes between layers
- [ ] Multiple consumers need the same data
- [ ] You're not sure where to put some logic
- [ ] You are adding an event kind, JSONL record, RPC payload, or config field
- [ ] UI / command code starts casting raw payload fields directly

→ Read [Cross-Layer Thinking Guide](./cross-layer-thinking-guide.md)

### When to Think About Code Reuse

- [ ] You're writing similar code to something that exists
- [ ] You see the same pattern repeated 3+ times
- [ ] You're adding a new field to multiple places
- [ ] **You're modifying any constant or config**
- [ ] **You're creating a new utility/helper function** ← Search first!
- [ ] Two files read the same untyped payload field with local casts
- [ ] Multiple branches update the same derived state from `kind` / `action`

→ Read [Code Reuse Thinking Guide](./code-reuse-thinking-guide.md)

### When Adding a Status / Digest / Fingerprint Field

- [ ] 這個欄位除了「偵測」之外，有「重入」嗎？（已完成者下次還會被看嗎）
- [ ] 處理失敗時會不會仍然蓋上「已完成」印記？
- [ ] digest 輸入是否包含所有決定結果的變數（配置／prompt／agent src／詞表）？
- [ ] 跳過時能交回先前的產物嗎？（不能＝假陰性）
- [ ] 該檔案有只讀契約嗎？（例：Review 不得改 `chapters/*.json`）
- [ ] 測試做了 RED 驗證嗎？（關掉修正 → 必須 fail）

→ Read [State-Field Re-entry Thinking Guide](./state-field-reentry-thinking-guide.md)

### When Verifying AI Cross-Review Results

- [ ] Reviewer claims "user input can be malicious" → Check the actual data source (internal manifest? user config? external API?)
- [ ] Reviewer flags "missing validation" → Is the data from a trusted internal source?
- [ ] Reviewer says "behavior change" → Read the code comments — is it intentional design?
- [ ] Reviewer identifies a "bug" in test → Mentally delete the feature being tested — does the test still pass? If yes → tautological test

**Common AI reviewer false-positive patterns**:
1. **Trust boundary confusion**: Treating internal data (bundled JSON manifests) as untrusted external input
2. **Ignoring design comments**: Flagging intentional behavior documented in code comments as bugs
3. **Variable misreading**: Not tracing a variable to its actual definition (e.g., Map keyed by path vs name)

**Verification rule**: Every CRITICAL/WARNING finding must be verified against the actual code before prioritizing. Budget ~35% false-positive rate for AI reviews.

---

## Pre-Modification Rule (CRITICAL)

> **Before changing ANY value, ALWAYS search first!**

```bash
# Search for the value you're about to change
grep -r "value_to_change" .
```

This single habit prevents most "forgot to update X" bugs.

---

## How to Use This Directory

1. **Before coding**: Skim the relevant thinking guide
2. **During coding**: If something feels repetitive or complex, check the guides
3. **After bugs**: Add new insights to the relevant guide (learn from mistakes)

---

## Contributing

Found a new "didn't think of that" moment? Add it to the relevant guide.

---

**Core Principle**: 30 minutes of thinking saves 3 hours of debugging.
