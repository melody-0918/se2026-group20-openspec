# Proposal

## Why

課堂加入碼與活動生命週期目前仍使用舊規則，學生也無法在活動結束後加入並查看完整的本堂歷史結果。依兩組已確認的 D13、D22 統一規格，可避免同堂活動重疊、讓加入碼安全重用，並讓仍開放課堂中的學生取得一致的歷史結果。

## What Changes

- **MODIFIED（D13、D22）**：加入碼改為新課堂使用 `AA000` 格式（前兩碼大寫英文字母，後三碼數字）；加入輸入去除首尾空白並轉大寫。關課立即釋放加入碼供新課堂使用，既有加入證明與在線計數仍綁定原課堂。既有開放課堂六碼加入碼維持有效。
- **MODIFIED（D13）**：同一課堂最多一個未結束活動，準備中與搶答中均計入；必須先結束才可建立下一個活動，衝突沿用 `ACTIVITY_ALREADY_ACTIVE` 並提示「請先結束目前的活動」。準備中活動可直接結束，關課時一併結束準備中及搶答中活動。
- **MODIFIED（D13）**：學生目前活動依序選取唯一未結束活動、以 `ended_seq` 判定最近結束活動、否則顯示等候；移除多個準備中活動的排序規則。
- **ADDED（D22）**：學生在課堂仍開放時可查看本堂所有已結束活動的歷史結果，限勝組與本人組資料；關課後不提供活動、題目或結果資料。關課頁提供「加入其他課堂」按鈕。
- **MODIFIED（D13、D22）**：準備中活動可直接結束並產生無勝組結果，CSV 匯出與 Notes 回填沿用既有無人作答處理；教師活動頁允許此操作，存在未結束活動時停用建立活動表單並顯示提示。
- `openspec/config.yaml` 的 D13、D22 描述已於提案時更新；另將 D12–D16 的關課描述改為一併結束所有未結束活動，其餘設定維持原樣並保留 `skillsScope`。

## Capabilities

### New Capabilities

無。

### Modified Capabilities

- `activities`：更新課堂加入碼生命週期、活動建立與結束限制、目前活動選取、學生關課頁及活動歷史存取規則。
- `quiz`：更新準備中直接結束的無勝組結算，以及仍開放課堂學生查詢所有已結束活動歷史結果的授權與欄位限制。

## Impact

- 影響 `guided_notes/activities.py`、`guided_notes/quiz.py`、學生與教師活動模板及既有活動／quiz 測試。
- 不需修改資料表；保留既有開放課堂六碼加入碼與多個準備中活動資料。
- 不修改 `guided_notes/results_csv.py`、notes 相關程式及在線狀態邏輯；準備中直接結束的活動由既有無人作答流程處理。
- 錯誤頁返回連結沿用 fix-error-return-links 的規則：建立衝突、結束已結束活動返回課堂控制頁，加入碼耗盡（`JOIN_CODE_UNAVAILABLE`）返回課程頁。
- 允許更新的既有測試僅限 `tests/test_activities.py` 中下列 6 個，原因皆為 D13／D22 規則改變：
  - `test_classroom_codes_and_team_names_are_scoped`：加入碼格式由六碼改為 `AA000`。
  - `test_latest_ended_activity_uses_end_sequence_when_timestamps_match`：原先同堂建立兩個準備中活動；改以舊資料插入保留結束順序與建立順序不同的鑑別力。
  - `test_active_activity_precedes_newer_preparing_activity`：搶答中時已不可建立新活動；改為驗證建立被拒且學生仍見搶答中活動。
  - `test_concurrent_start_requests_allow_only_one_active_activity`：同堂兩個準備中活動只可能來自舊資料；改以舊資料插入。
  - `test_browser_app_errors_render_chinese_html_with_contextual_return_links`：先建立第二個活動再開始的衝突改為建立衝突，訊息改為「請先結束目前的活動」。
  - `test_other_errors_in_own_classroom_keep_classroom_and_student_return_links`：同上改為建立衝突，返回課堂控制頁的預期不變。
- 其他測試檔（含 `test_quiz.py`、`test_online_presence.py`、`test_results_csv.py`、`test_google_login.py`、`test_notes.py`）與 `test_activities.py` 中其他測試的既有預期不得修改；可新增測試。

## Out of Scope

- 數字組別。
- 分頁獨立身分。
- Google 登入。
- 欄位旁錯誤提示。
- 修改 notes 程式與資料表、`results_csv` 程式及在線狀態邏輯。
- 修改 quiz 送出、順位及一般快照邏輯；僅涵蓋 D13 準備中直接結束時正確回傳無勝組。
