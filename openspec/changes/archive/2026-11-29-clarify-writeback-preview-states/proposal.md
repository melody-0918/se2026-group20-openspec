# Proposal

## Why

SpecKit 組在共同需求「Issue #19 C1-A–C 雙組確認」要求兩組統一回填預覽的狀態呈現。本組已完成 C1-A（課堂頁「預覽回填講義」），但 C1-B 與 C1-C 仍有落差：

- 「活動尚未結束」與「已結束但結算結果尚未完成」目前共用同一句「活動尚未結束並完成結算。」，教師無法判斷該先結束活動還是稍後重試。
- 全部題目都沒有勝組時，預覽仍提供「確認回填」，確認後伺服器回報 `verified`，看起來像完成了一次回填，實際上沒有任何內容可寫。
- 勝組資料缺失或不符時，大部分情況已以 `RESULT_CATALOG_MISMATCH` 阻止寫入，但快照元素型別不符時會變成 500 錯誤，且規格沒有明寫「不推測勝組」。

## What Changes

- **C1-C 分開提示（兩組已確認，Issue #19 C1-C）**：錯誤代碼維持 `409 RESULT_NOT_READY`，只依原因改中文訊息：
  - 活動尚未結束（準備中、搶答中，或快照 `closed=False`）：「活動尚未結束，請先結束活動再回填。」
  - 活動已結束但快照 `settled=False`，或結算 Provider 以 `RESULT_NOT_READY` 表示結果無法取得：「活動已結束，但結算結果尚未完成，請稍後再試。」
- **C1-C 全部題目無勝組（兩組已確認，Issue #19 C1-C；D07）**：
  - 回填預覽照常回傳 200，顯示略過題數，並在回應中標示沒有可回填的內容。
  - Guided Notes 頁顯示「所有題目都沒有勝組，沒有可回填的內容。」，並停用「確認回填」按鈕。
  - 伺服器在確認回填時以新錯誤代碼 `409 WRITEBACK_NOTHING_TO_WRITE` 拒絕，訊息同上，不讀取或寫入 Sheets，也不記錄回填嘗試。
- **部分題目無勝組（D07，維持現行）**：只略過無勝組題目，其他題目照常確認回填。
- **C1-B 勝組缺失或不符（兩組已確認，Issue #19 C1-B）**：維持現行 `409 RESULT_CATALOG_MISMATCH`，並補上快照元素型別檢查，讓不是結算結果格式的資料也以同一錯誤拒絕，不變成 500。規格明寫 Notes 不得用組名、答案內容或其他資料推測勝組。
- 原有規則不變：只能回填已結束、已結算、符合活動固定講義版本的結果（R10、D06、D11）。

## Out of Scope

- 不新增錯誤代碼取代 `RESULT_NOT_READY`；CSV 匯出與其他模組看到的代碼不變。
- 不修改 Google Sheets 寫入、回讀、覆寫確認與恢復流程本身（D09）。
- 不修改 Picker、授權、匯入相關程式。
- 不修改 `activities.py`、`quiz.py`、`discussion*.py`、`results_csv.py`；結算 Provider 的契約（含查無活動時回傳 `None`）維持不變。
- 不改變 Provider 回傳 `None`、快照教師或活動不符時的 `404 ACTIVITY_NOT_FOUND`。
- 不修改課堂頁「預覽回填講義」按鈕（C1-A 已完成）。

## Capabilities

### New Capabilities

（無）

### Modified Capabilities

- `guided-notes`：修改「以已結算的固定版本結果回填」的未就緒訊息與勝組資料檢查規則；新增「全部題目無勝組時不提供確認回填」需求。

## Impact

- 程式：`guided_notes/notes.py`（`_writeback`）、`guided_notes/notes_writeback.py`（`process_writeback`、`_result_targets`、`_review`）、`guided_notes/templates/notes.html`。notes 模組由組員 A 負責，A 已同意本次修改。
- API：回填預覽與確認回應的 `writeback_review` 多一個 `writable` 布林欄位；確認回填多一個錯誤代碼 `WRITEBACK_NOTHING_TO_WRITE`。`RESULT_NOT_READY` 只改訊息文字。
- 測試：`tests/test_notes.py`、`tests/test_classroom_rules.py` 中「全部無勝組仍可確認」的兩處斷言須改為「確認被拒絕」（詳見 design.md）。
- 共同需求：依 SpecKit shared-requirements「Issue #19 C1-A–C 雙組確認」。新錯誤代碼 `WRITEBACK_NOTHING_TO_WRITE` 須同步告知 SpecKit 組。
