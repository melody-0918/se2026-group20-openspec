# Design

## Context

動機見 proposal.md 的「Why」。以下是目前程式的實際行為（檢查自 `guided_notes/notes.py`、`guided_notes/notes_writeback.py`、`guided_notes/quiz.py`）。

**回傳 `RESULT_NOT_READY` 的位置（目前共兩處，訊息相同）：**

| 位置 | 觸發條件 | 正式流程何時發生 |
| --- | --- | --- |
| `notes.py` `_writeback`：`activity["status"] != "ended"` | 依課程查到的活動仍為準備中或搶答中 | 常見：教師在 notes 頁輸入未結束活動的識別碼。這項檢查在呼叫 Provider 之前，不會呼叫 Provider |
| `notes_writeback.py` `process_writeback`：`not snapshot.closed or not snapshot.settled` | Provider 回傳的快照未關閉或未結算 | 正式流程幾乎不會發生。`quiz.get_ended_snapshot` 只在活動未結束時回 `closed=False, settled=False`，而 `_writeback` 已先擋下未結束活動；只在兩次讀取之間狀態不一致，或日後換成其他 Provider 時才會出現 |

另外有第三條隱含路徑：`_writeback` 呼叫 `get_snapshot(...)` 時 Provider 拋出 `AppError("RESULT_NOT_READY", ...)`。目前會原樣傳出 Provider 自己的訊息（測試 `provider_not_ready` 使用「結算未完成。」）。正式 `get_ended_snapshot` 不會拋出，但 Provider 契約允許。

**「已結束但未結算」實際何時發生：** 正式系統在活動結束時就固定結算，`get_ended_snapshot` 對已結束活動一定回 `closed=True, settled=True`。因此第二種訊息只會出現在以下情況：（a）Provider 回傳 `closed=True, settled=False`；（b）Provider 拋出 `RESULT_NOT_READY`。這兩者都在已確認活動為「已結束」之後。Provider 回傳 `None` 依既有契約表示「查無活動或教師無權」，目前回 `404 ACTIVITY_NOT_FOUND`，不屬於「結果尚未完成」。

**全部無勝組的現行行為：** `_result_targets` 回傳空 `targets`。預覽會讀取來源並保存一份沒有目標的計畫，回傳 200 `preview`。確認時 `_process` 會再讀一次 Sheets、呼叫 `mark_writeback_attempted`，接著因為沒有要寫入的內容而回 `verified`。頁面只在 `status == "verified"` 時隱藏確認按鈕，所以預覽階段仍可按「確認回填」。

**C1-B 的現行涵蓋（`_result_targets`）：**

| 情況 | 現行處理 | 結論 |
| --- | --- | --- |
| 題目集合缺題、多題、重複或不在固定清單 | `RESULT_CATALOG_MISMATCH` | 已涵蓋 |
| `winner_id=None` 但帶有答案 | `RESULT_CATALOG_MISMATCH` | 已涵蓋（無對應測試） |
| `winner_id` 為空字串、只有空白或不是字串 | `RESULT_CATALOG_MISMATCH` | 已涵蓋（只測空字串） |
| 有勝組但答案缺格、多格、重複或不在固定清單 | `RESULT_CATALOG_MISMATCH` | 已涵蓋 |
| 答案文字不是字串 | `RESULT_CATALOG_MISMATCH` | 已涵蓋 |
| 快照本身不是 `EndedSnapshot` | `_writeback` 回 `RESULT_CATALOG_MISMATCH` | 已涵蓋 |
| 快照版本與活動固定版本不符 | `RESULT_CATALOG_MISMATCH` | 已涵蓋 |
| 預覽後勝組改變 | 確認時比對保存的計畫，回 `RESULT_CATALOG_MISMATCH` | 已涵蓋 |
| **`questions` 或 `answers` 的元素不是 `QuestionResult`／`Answer`（例如 dict）** | 存取屬性時拋出 `AttributeError`，變成 `500 INTERNAL_ERROR` | **缺口**：仍不會寫入 Sheets（檢查在讀取 Sheets 之前），但錯誤代碼不對 |
| 不推測組名 | Notes 只使用 `winner_id` 與該勝組提供的答案，不讀組名，也不從答案推測勝組 | 行為已符合，主規格沒有明寫 |

所有上述檢查都在 `sheets_factory()` 之前執行，所以不會讀取或寫入 Sheets。

**與其他模組的介面：** 輸入仍為 B 提供的 `NOTES_ENDED_SNAPSHOT(teacher_id, activity_id) -> EndedSnapshot | None`，DTO 不變。本次不修改 `quiz.py`、`activities.py`、`results_csv.py`。對外輸出：回填預覽與確認回應（JSON 的 `writeback_review`，或 HTML 頁面）。錯誤代碼：`RESULT_NOT_READY`（409，只改訊息）、`RESULT_CATALOG_MISMATCH`（409，不變）、新增 `WRITEBACK_NOTHING_TO_WRITE`（409）。

**動態辨識與小題標號：** 本次不改變題號、題組與填空格的辨識（`parse_layout`），也不改變寫入流程。全部無勝組時，確認在讀取 Sheets 前就被拒絕，所以不會碰到任何格位或小題標號。

**機敏設定：** 本次不新增或讀取任何 OAuth 檔、教師密碼或 secret key。既有設定仍以環境變數指向 repo 外的檔案。

## Goals / Non-Goals

**Goals:**

- 依原因分開兩種未就緒訊息，代碼仍為 `RESULT_NOT_READY`。
- 全部無勝組時，預覽可以檢視，但伺服器與頁面都不允許確認回填。
- C1-B 的不合法結算資料一律以 `RESULT_CATALOG_MISMATCH` 拒絕，不會變成 500。

**Non-Goals:**

- 不改變 Provider 契約，也不改變 `None` 的意義。
- 不調整部分無勝組、來源變動、衝突、未驗證等既有回填狀態。

## Decisions

### D1：訊息依「哪一層判定未就緒」決定

- `_writeback` 檢查到活動狀態不是 `ended` → 「活動尚未結束，請先結束活動再回填。」
- `process_writeback` 中，`snapshot.closed` 為 False → 同上「活動尚未結束…」，因為 Provider 認為活動沒有結束。
- `process_writeback` 中，`closed=True` 但 `settled=False` → 「活動已結束，但結算結果尚未完成，請稍後再試。」
- `_writeback` 呼叫 Provider 時捕捉 `AppError`，若代碼為 `RESULT_NOT_READY`，改用「活動已結束，但結算結果尚未完成…」重新拋出（409）。此時本地資料庫已確認活動為已結束。其他代碼（例如 `CATALOG_NOT_FOUND`）原樣傳出，保留既有情境「Provider 拒絕與固定講義不符的活動題號」。

兩句訊息定義為 `notes_writeback.py` 的模組常數，`notes.py` 匯入使用，避免文字重複。

*替代方案：* 新增 `RESULT_NOT_SETTLED` 代碼。不採用，因為使用者已決定不新增代碼，以免影響 CSV 匯出與既有測試。

### D2：Provider 回傳 `None` 維持 404

主規格明定 Provider 在「活動不存在或教師無權」時回傳 `None`。雖然 `find_writeback_activity` 已先確認所有權，`None` 仍代表 Provider 無法辨識該活動，而不是「結果還在計算」。改成 `RESULT_NOT_READY` 會讓教師以為稍後重試就能成功。因此驗收情境中的「結算 Provider 無法提供結果」，對應的是 Provider 拋出 `RESULT_NOT_READY`，或回傳 `settled=False`。

*替代方案：* `None` 改回 409 第二種訊息。不採用，因為會改變跨模組契約，且需要 B 同意。

### D3：全部無勝組以 `writable` 欄位與新錯誤代碼表示

- `_review` 增加 `"writable": bool(plan["entries"])`。所有狀態都帶這個欄位，前端不必自己判斷。
- `process_writeback` 在 `_result_targets` 之後、取得鎖與 `sheets_factory()` 之前加入檢查：若 `preview_id is not None and not targets`，拋出 `AppError("WRITEBACK_NOTHING_TO_WRITE", "所有題目都沒有勝組，沒有可回填的內容。", 409)`。這樣確認不會讀取或寫入 Sheets，也不會呼叫 `mark_writeback_attempted`。`preview_id` 是否過期不影響結果；即使沒有預覽，只要沒有內容可寫就一律拒絕。
- 預覽（`preview_id is None`）維持現行流程：讀取來源、保存計畫、回傳 200 `preview` 與 `skipped_count`，並帶 `writable=false`。
- `notes.html`：`writable` 為 false 時，在略過題數那一行下方顯示「所有題目都沒有勝組，沒有可回填的內容。」，確認表單的按鈕加上 `disabled`。現有文案「略過 N 題無勝組題目。」保留，既有測試仍依此斷言。

*錯誤代碼命名：* 沿用 `WRITEBACK_CONFLICT` 的 `WRITEBACK_` 前綴，表示這是回填動作本身被拒絕，而不是結算資料有誤（`RESULT_*`）。使用 409，與其他「目前狀態不允許此操作」的代碼一致。

*替代方案：* 預覽時就回 409。不採用，因為 C1-C 要求全部無勝組時仍要顯示略過預覽。

### D4：C1-B 只補型別檢查

在 `_result_targets` 開頭檢查 `snapshot.questions` 的每個元素都是 `QuestionResult`，每個 `answers` 元素都是 `Answer`，否則回 `_result_mismatch()`。其他檢查已經足夠，不再改動。規格補上一個明確情境：勝組資料缺失或不符時報錯、阻止寫入、不推測組名。

## Risks / Trade-offs

- [舊的全部無勝組預覽頁仍保留可按的確認按鈕，例如部署前開啟的頁面] → 伺服器端同樣會拒絕，結果安全。
- [`writable` 是新增欄位，SpecKit 組的前端或測試未必有對應欄位] → 只新增，不移除既有欄位。建議透過共同需求文件告知 SpecKit 組新代碼 `WRITEBACK_NOTHING_TO_WRITE`。
- [第二種訊息在正式流程中幾乎不會出現，人工驗收難以重現] → 以自動測試模擬 Provider 拋出 `RESULT_NOT_READY` 與回傳 `settled=False` 的情況。人工驗收只涵蓋第一種訊息與全部無勝組。
- [改寫 Provider 拋出的 `RESULT_NOT_READY` 訊息會蓋掉 Provider 原本的文字] → 這是刻意的統一；代碼不變。

## Migration Plan

無資料庫或資料格式變更。既有的全部無勝組回填紀錄（舊版本曾記為 attempted／verified）保持不變；重新預覽時會帶 `writable=false`，確認時會被拒絕。回復方式是還原這三個檔案。

## 需修改的既有測試

全文搜尋確認，沒有任何測試斷言舊訊息「活動尚未結束並完成結算。」，所以**訊息文字的改變不會讓任何既有測試失敗**。需要修改的是「全部無勝組仍可確認並得到 `verified`」的斷言，因為新規則要求伺服器拒絕：

1. `tests/test_notes.py::test_writeback_leaves_no_winner_cells_untouched[all-skipped]`：目前斷言確認後 `status == "verified"`。須改為 `409 WRITEBACK_NOTHING_TO_WRITE`，確認時不讀取 Sheets，並斷言預覽 `writable is False`。`one-skipped` 分支行為不變。
2. `tests/test_classroom_rules.py::test_preparing_end_yields_no_winner_results_csv_and_skipped_writeback`：準備中直接結束後全部無勝組。目前斷言確認得到 `verified`，須改為被拒絕且 `sheets.writes` 不變。此測試檔屬於 align-speckit-confirmed-rules，這裡只改回填的斷言，不動活動與 CSV 部分。

建議擴充但不屬於「必須修改」的測試：

- `tests/test_notes.py::test_invalid_settlement_does_not_reach_google`：對 `active_activity`、`not_closed` 斷言第一種訊息，對 `pending`、`provider_not_ready` 斷言第二種訊息；新增 C1-B 案例（`winner_id=None` 但帶答案、只有空白的 `winner_id`、非字串 `winner_id`、`questions` 元素不是 DTO）。

不受影響：`tests/test_notes_picker.py:461`、`tests/test_classroom_rules.py::test_writeback_preview_button_posts_to_notes_preview_and_skips_no_winner`（部分無勝組，且「略過 N 題無勝組題目。」文案保留）。
