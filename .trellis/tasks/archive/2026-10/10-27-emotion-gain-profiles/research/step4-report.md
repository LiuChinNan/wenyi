# Step 4 結果報告（2026-10-27，strata SC117-Qwen3.8-Flash-Next-IQ3_S，n=3/檔）

原始資料：step4-results.json；腳本：step4_run.py（構造集 15 段×2 檔×3 輪）。

## 達標項（PRD A3）

| 條件 | 結果 |
|---|---|
| amplified：核心顯化不再報 added | ✅ A1（`あっ→糟了`）0/3；E1（`見られた→完了`）0/3 — faithful 全是 3/3 added |
| 命題型增譯兩檔全攔 | ✅ D1/D2/D3 兩檔皆 3/3 added；B3 3/3 added |
| faithful 行為穩定 | ✅ 14 issues ×3 輪完全一致（A/B/D/E 全 3/3、零雜訊） |
| missing 檢出不降 | ✅ C1/C2/C3 兩檔 missing/mistranslation 俱在 |
| B1 真重建不誤報 | ✅ 兩檔 0/3 |

## 未全達項（需 Gate B 裁決）

| 案例 | faithful | amplified | 我的期望 | 判讀 |
|---|---|---|---|---|
| A3 `うっ……頭が。`→「呜……完了，头要裂了」 | added 3/3 | added 2/3 | amplified=none | 「要裂了」是疼痛程度超載，amplified 禁連鎖放大條款本就不許——**我的期望標錯，模型判對** |
| B2 `──逃げなきゃ。`→「──糟了，我得逃」 | 3/3 | 1/3 | 兩檔 3/3 | amplified 對純 `糟了` 自語僅 1/3 攔——**誤殺率低但不一致** |
| E2 `はあ……やっぱりだめか。`→「唉……糟了，…」 | 3/3 | 1/3 | amplified=none | 同上類 |
| E3 `ううっ……`→「呜……受不住了……」 | 3/3 | 1/3 | amplified=none | 「受不住了」含自我評估，amplified 條款未明確授權——判成 added 可辯 |

## 結論

- 差分方向正確：faithful 穩定嚴格、amplified 對純顯化放行（A1/E1 完全通過）、
  事實層禁令完好無損（D 組零失守）。
- 殘差集中在「顯化語含程度/評估超載」的邊界案例（A3/E3 類）與 low-commit
  自語的判定不一致（B2/E2 1/3）。
- 建議：期望標籤修正（A3/E3เปลี่ยน amplified=added 合法），B2/E2 類的 1/3 誤殺
  屬「拿不準仍報」的路徑，不擴權；觀察真書 seg40（Step 5）實戰表現再定。
