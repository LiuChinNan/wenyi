# Design: Web term review 支援 --canonical/--alias-to 變體

## 1. Scope / Trigger

- Trigger：Web 存檔鏈路缺 CLI 已有的一對互斥變體，alias term 在 Web 永遠存不了（400 守門）。
- 範圍：前端型別 + hook + TermCard 輸入 + 兩條送出路徑（single fix / batch rows）+ 後端兩處透傳。**不**改列表 API、不動 translator/assemble/adopt。

## 2. Signatures

```python
# 後端既有（trans_novel/glossary/review_loop.py:55-73），免改
def fix_all(store, *, term, ..., alias_to: str = "", ..., canonical: bool = False) -> FixResult
```

```typescript
// 前端新增（frontend/src/types.ts）
interface GlossaryFixRequest { term: string; ...; alias_to?: string; canonical?: boolean; idx?: string[]; revision: GlossaryRevision }
interface GlossaryDirtyOp { term: string; ...; alias_to?: string; canonical?: boolean; prev: GlossaryTermRow }
interface NlpFixRow { term: string; idx: string; ...; alias_to?: string; canonical?: boolean; ... }
```

```python
# 後端透傳（trans_novel/speech_web.py）
_handle_glossary_fix:  result = fix_all(..., alias_to=payload.get("alias_to") or "", canonical=bool(payload.get("canonical")), ...)
nlp-fix-apply 行:      result = fix_all(..., alias_to=row.get("alias_to") or "", canonical=bool(row.get("canonical")), ...)
```

## 3. Contracts

- 請求欄位：`canonical?: boolean`（預設 false/absent = 不提升）；`alias_to?: string`（空 = 不掛靠）。
- 互斥：兩者並存且皆有效 → 後端 `ValueError("--canonical 与 --alias-to 互斥")` → 400，零寫庫（既有行為，免改）。前端鏡像互斥（勾選清對方），防誤觸。
- 回應不變：既有 `GlossaryFixResult` 鍵名不動。
- 語義對齊 CLI：`canonical=true` ≡ `nlp-fix fix T --type X --canonical`；`alias_to=M` ≡ `--alias-to M`（master 須已註冊，否則 400 既有錯）。

## 4. Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| `canonical=true` 且 `alias_to` 非空 | 400 互斥錯，零寫庫 |
| `canonical=true`，term 是 alias | 提升為 master（canonical.json + DB aliases 雙寫，既有 `fix_all` 行為） |
| `alias_to=M`，M 未註冊 | 400 既有錯（character/term 兩分支），零寫庫 |
| 兩者皆空 | 原 plain-fix 行為（含 alias 守門 400） |
| revision 不符 | 409 stale，草稿保留（既有） |

## 5. Good / Base / Bad Cases

- Good：`ゼミ`（`羽根田ゼミ` 的 alias）勾提升 → 保存成功，等效 CLI。
- Base：普通 term 不碰兩控制 → 行為與改前一致。
- Bad：兩者並存 → 400；`alias_to` 指未註冊 master → 400。

## 6. Tests Required

- 後端（`tests/test_speech_web.py` 或 glossary web 測試）：`canonical=true` 經 `/glossary/fix` 提升成功；並存 → 400；既有 alias 守門測試保留。
- 前端（`GlossaryGrid.test.tsx` 或 TermCard 測試）：勾選/填值互斥；`submitGlossaryFix` 收到 `canonical`；`submitNlpFixApply` 行含 `canonical`。
- 回歸：`uv run pytest tests/test_speech_web.py tests/test_glossary_review_loop.py`；前端 `vitest` 相關套件。

## 7. Wrong vs Correct

#### Wrong
```python
# Web 特例繞過守門：plain fix 直接寫 alias row，製造第二身份
result = fix_all(gstore, term=term, target=..., ...)  # 缺 canonical → alias 守門 400（現狀正確，勿繞過）
```
#### Correct
```python
result = fix_all(
    gstore, term=term, ...,
    alias_to=payload.get("alias_to") or "",
    canonical=bool(payload.get("canonical")),
    ...
)
```

## Data flow

`TermCard`（alias_to input + canonical checkbox，互斥）
→ `addDirty` → `useGlossaryReview` merge/send
→ `saveAll` → `POST /glossary/fix` ／ `GrepScroller` rows → `POST /glossary/nlp-fix-apply`
→ `fix_all(canonical, alias_to)`（既有互斥 + 守門）。

## Rollback

全加性：`canonical` 缺省 = 不提升；前端控制不碰既有欄位。任一步 revert 即回退到改前行為。
