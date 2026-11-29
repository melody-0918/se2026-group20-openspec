# Tasks

## 1. C1-C 未結束／未結算分開提示

- [x] 1.1 在 `guided_notes/notes_writeback.py` 定義兩句訊息常數：「活動尚未結束，請先結束活動再回填。」「活動已結束，但結算結果尚未完成，請稍後再試。」`process_writeback` 中，`closed=False` 使用第一句，`closed=True, settled=False` 使用第二句，代碼維持 `409 RESULT_NOT_READY`。驗證：`test_invalid_settlement_does_not_reach_google` 的 `not_closed` 斷言第一句，`pending` 斷言第二句。
- [x] 1.2 在 `guided_notes/notes.py` `_writeback` 中，活動狀態不是 `ended` 時改用第一句。呼叫 `NOTES_ENDED_SNAPSHOT` 時捕捉 `AppError`，只把 `RESULT_NOT_READY` 改成第二句後重新拋出，其他代碼原樣傳出。驗證：`active_activity` 斷言第一句且 Provider 未被呼叫；`provider_not_ready` 斷言第二句；`test_writeback_preserves_quiz_catalog_error_without_contacting_sheets` 仍得到 `404 CATALOG_NOT_FOUND`。
- [x] 1.3 確認 Provider 回傳 `None`，以及快照教師或活動不符時，仍回 `404 ACTIVITY_NOT_FOUND`。驗證：在 `test_invalid_settlement_does_not_reach_google` 新增 `provider_none` 案例，斷言 404 且不讀取 Sheets；`other_teacher` 維持 404。

## 2. C1-C 全部題目無勝組

- [x] 2.1 在 `notes_writeback.py` `_review` 回應加入 `writable`（有目標格為 true）。驗證：部分無勝組預覽 `writable is True`，全部無勝組預覽 `writable is False`，且仍為 200 `preview`，`skipped_count` 等於題數。
- [x] 2.2 在 `process_writeback` 中，`_result_targets` 之後、讀取 Sheets 之前：若為確認且沒有目標格，拋出 `409 WRITEBACK_NOTHING_TO_WRITE`「所有題目都沒有勝組，沒有可回填的內容。」驗證：修改 `tests/test_notes.py::test_writeback_leaves_no_winner_cells_untouched[all-skipped]`，確認改為斷言 409 該代碼、`sheets.reads` 在確認前後相同、無寫入，且 `notes_writebacks.attempted` 仍為 0；`one-skipped` 分支維持可確認並寫入。
- [x] 2.3 修改 `tests/test_classroom_rules.py::test_preparing_end_yields_no_winner_results_csv_and_skipped_writeback` 的確認斷言：由 `verified` 改為 `409 WRITEBACK_NOTHING_TO_WRITE`，`sheets.writes` 不變。活動、學生頁與 CSV 部分的斷言不動。驗證：該測試通過。
- [x] 2.4 在 `guided_notes/templates/notes.html` 中，`writable` 為 false 時顯示「所有題目都沒有勝組，沒有可回填的內容。」，並讓確認表單的按鈕加上 `disabled`。保留「略過 N 題無勝組題目。」文案。驗證：新增 HTML 測試，全部無勝組預覽頁含該訊息與 `<button disabled>`；部分無勝組頁的按鈕未停用。`test_writeback_preview_button_posts_to_notes_preview_and_skips_no_winner` 仍通過。

## 3. C1-B 勝組缺失或不符

- [x] 3.1 在 `_result_targets` 開頭檢查 `questions` 元素為 `QuestionResult`、`answers` 元素為 `Answer`，否則回 `RESULT_CATALOG_MISMATCH`。驗證：在 `test_invalid_settlement_does_not_reach_google` 新增 `non_dto_question`（題目元素為 dict），斷言 409 而不是 500，且不讀取 Sheets。
- [x] 3.2 補齊勝組缺失或不符的測試案例：`winner_id=None` 但帶答案、`winner_id` 只有空白、`winner_id` 非字串。三者皆斷言 `409 RESULT_CATALOG_MISMATCH` 且不讀取或寫入 Sheets。驗證：`.venv\Scripts\python.exe -m pytest tests/test_notes.py -k invalid_settlement` 通過。

## 4. 整合檢查

- [x] 4.1 執行完整測試：`.venv\Scripts\python.exe -m pytest`，全部通過；確認 `git diff --stat` 沒有修改 `activities.py`、`quiz.py`、`discussion*.py`、`results_csv.py`，也沒有修改 Picker、授權、匯入程式。
- [x] 4.2 執行 `openspec validate clarify-writeback-preview-states --strict`，結果為通過。

> 實作說明：為了不修改清單外的既有測試，1.1–1.3 與 3.1–3.2 的斷言沒有加進 `test_invalid_settlement_does_not_reach_google`，而是寫在 `tests/test_notes.py` 新增的獨立測試：`test_writeback_not_ready_messages_tell_causes_apart`（5 例，涵蓋準備中、搶答中、`closed=False`、`settled=False`、Provider 拋出 `RESULT_NOT_READY`，預覽與確認都斷言）、`test_writeback_provider_none_stays_activity_not_found`、`test_writeback_rejects_missing_or_mismatched_winner_without_guessing`（7 例）。2.4 的 HTML 測試是 `test_writeback_page_disables_confirm_only_when_nothing_to_write`（2 例）。原有的 `test_invalid_settlement_does_not_reach_google` 未修改，仍然通過。

## 5. 人工驗收（由人執行，AI 不勾選）

- [x] 5.1 示範模式：建立課堂與活動並保持「準備中」，到課程的 Guided Notes 頁「結算後回填」輸入該活動識別碼並按「預覽勝組答案」。預期看到「活動尚未結束，請先結束活動再回填。」，頁面沒有預覽表格或確認按鈕。
  - 真人驗收（依組員 B 人工回報）　示範模式下，活動準備中時，在 notes 回填頁以活動識別碼預覽，顯示 `RESULT_NOT_READY`「活動尚未結束，請先結束活動再回填。」活動開始（搶答中）後再次預覽，同樣顯示「活動尚未結束，請先結束活動再回填。」
- [ ] 5.2 真實 Guided Notes 驗收（執行者：組員 A）：以真實 Google Sheets 來源的講義建立活動並開始，無人作答即結束。在課堂頁按「預覽回填講義」，預期看到「略過 N 題無勝組題目。」（N 為全部題數）與「所有題目都沒有勝組，沒有可回填的內容。」，「確認回填」按鈕為停用狀態。待組員 A 驗收，於 PR 中追蹤。
  - 改列原因　示範講義沒有真實 Sheets 來源，`process_writeback` 在 `find_version` 就回 `RESULT_CATALOG_MISMATCH`，走不到略過判斷，因此無法在示範模式執行。按鈕停用已由自動測試 `test_writeback_page_disables_confirm_only_when_nothing_to_write` 涵蓋。
- [ ] 5.3 真實 Guided Notes 驗收（執行者：組員 A）：以兩份不同版面的真實 Google Sheets 測試副本（一份單題、一份含跨列題組和合併答案格）分別完成以下檢查：（a）部分題目無人作答的活動可正常確認回填，只寫入有勝組題目，無勝組題目的答案格與小題標號保持原樣；（b）全部無人作答的活動只能預覽，確認按鈕停用，雲端原表沒有任何變動。待組員 A 驗收，於 PR 中追蹤。
