# Test Isolation Guide

> **Purpose**: 硬化 mock stdlib 的測試時，容忍無關的平台探測，不要斷言 mock「從未被呼叫」。

---

## The Problem

**mock 了 stdlib 函式後用 `assert_not_called()` 斷言「從未被呼叫」——在隔離跑時會紅，全套件跑時卻綠。**

真實案例（r18-register-keep session，oracle_high_end_review.md §2 row 16、handoff 0811_0133 §6 item 5）：

- 測試：`tests/test_cli.py::test_translate_reports_missing_api_key_before_inspecting_input`（test_cli.py:506-526）。
- 目的：驗證 CLI 在檢查 API key 之前**不檢查輸入檔案**。
- 原實作：mock `trans_novel.cli.os.path.isfile` 後 `assert_not_called()`。
- 症狀：**隔離跑紅、全套件綠**——mock 隔離假象。
- 根因：某第三方平台探測呼叫 `os.path.isfile('/etc/os-release')`，被 mock 捕獲 → `assert_not_called()` 失敗。該探測與被測行為無關，只是恰好經過同一個被 mock 的函式。

---

## Wrong vs Correct

### Wrong（斷言 mock 從未被呼叫）

```python
with patch("trans_novel.cli.os.path.isfile", return_value=True) as isfile:
    result = CliRunner().invoke(app, ["translate", missing])
isfile.assert_not_called()   # ❌ 平台探測的 /etc/os-release 呼叫會打爆這個斷言
```

### Correct（容忍無關探測，只斷言特定輸入未被檢查）

```python
# tests/test_cli.py:511-526
with (
    patch("trans_novel.cli._load_config", return_value=cfg),
    patch(
        "trans_novel.cli.os.path.isfile",
        side_effect=lambda p: p == "/etc/os-release",   # ✅ 只放行平台探測
    ) as isfile,
    patch.dict(os.environ, {}, clear=True),
):
    result = CliRunner().invoke(app, ["translate", missing])

# ✅ 斷言「特定輸入檔案」不在被檢查清單，而非「從未被呼叫」
inspected = [c.args[0] for c in isfile.call_args_list]
self.assertNotIn(missing, inspected)
```

關鍵差異：

1. `side_effect=lambda p: p == "/etc/os-release"`——讓無關的平台探測**正常返回**（True），不干擾測試環境；其他路徑返回 False。
2. `assertNotIn(missing, [c.args[0] for c in isfile.call_args_list])`——斷言**具體的輸入檔案**沒被檢查，而不是斷言 mock 零呼叫。平台探測的呼叫被容忍。

---

## Reusable Pattern

**當硬化一個 mock stdlib 函式的測試時：**

1. **先問**：這個 stdlib 函式是否會被與被測行為無關的第三方程式碼呼叫？（`os.path.isfile`、`os.environ`、`time`、`platform` 探測等是常見受害者）
2. **用 `side_effect` 精確放行**無關呼叫，而不是 `return_value` 一刀切。
3. **斷言具體行為**（「X 沒被檢查」「Y 沒被呼叫」），不要斷言「mock 從未被呼叫」。
4. **隔離跑驗證**：`pytest <單一測試檔>` 必須與全套件同綠。隔離紅 + 全套件綠 = mock 隔離假象，是測試 bug 的訊號，不是環境問題。

---

## Common Mistakes

- **`assert_not_called()` 斷言 stdlib mock**：只要有任何無關路徑（平台探測、第三方庫初始化）經過該函式就會誤報。改用「特定參數未出現」斷言。
- **忽略「隔離紅、全套件綠」的訊號**：這代表測試依賴了其他測試的執行順序或副作用（mock 洩漏），必須修，不能當沒看見。
- **用 `return_value=True` 一刀切 mock**：會讓測試環境失真（例如輸入檔案「存在」）。用 `side_effect` 精確控制每個路徑。
- **修測試時只改斷言不改 mock 行為**：`side_effect` 放行無關呼叫 + 精確斷言，兩者都要，缺一不可。