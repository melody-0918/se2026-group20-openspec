# Tasks

## 1. 課堂加入碼與活動生命週期

- [x] 1.1 新課堂加入碼改為全域可用的兩大寫字母加三位數字，加入時正規化大小寫與首尾空白；驗證 `tests/test_activities.py` 涵蓋 `AB123`、小寫／空白輸入、舊開放六碼相容、關課後同碼重用、舊 proof 仍屬原課堂，以及碼重用後舊 proof 對新課堂的在線心跳被拒絕且新課堂在線人數為 0。
- [x] 1.2 活動建立拒絕同堂已有準備中或搶答中活動（`ACTIVITY_ALREADY_ACTIVE`、「請先結束目前的活動」），結束允許準備中直接轉已結束，關課結束所有未結束活動；驗證先拒絕第二個、並行建立只成功一個、結束後可建新活動，以及以直接寫入資料庫建立的舊多個準備中資料保留且可逐一結束的自動測試。
- [x] 1.3 教師課堂頁允許準備中活動直接結束，存在未結束活動時停用建立表單並顯示提示；結束已結束活動回 `ACTIVITY_NOT_ACTIVE` 新訊息，錯誤頁返回課堂控制頁；驗證教師頁面與錯誤頁返回連結的自動測試。

## 2. 權威狀態與學生歷史結果

- [x] 2.1 目前活動選取改為唯一未結束活動、否則以 `ended_seq` 最近結束活動、否則等候；驗證同結束時間仍由 `ended_seq` 決定的測試。
- [x] 2.2 提供仍開放課堂的已結束活動歷史資料，依 D06 限制為勝組及本組欄位；學生頁於目前活動下方依 `ended_seq` 呈現「本堂歷史結果」，關課後不呈現；驗證晚加入學生、多場歷史活動、欄位隔離、其他課堂 proof 被拒與關課短路的自動測試。
- [x] 2.3 學生關課頁（伺服器渲染及輪詢中轉為關課畫面）增加「加入其他課堂」次要導覽按鈕，只有按下才導向加入頁；驗證關課頁回應內容與按鈕導覽。

## 3. 結算、測試與人工驗收

- [x] 3.1 準備中活動直接結束時為每題產生無勝組結果與 `winner_id=None`、`answers=()` 快照，且不修改 `results_csv` 與 notes 程式；驗證教師結果 API、學生結果資料、Notes 快照 DTO、CSV 每題僅有題號一列，以及回填預覽 `skipped_count` 等於題數的自動測試。
- [x] 3.2 僅更新 proposal 列出的 6 個 `tests/test_activities.py` 測試：`test_classroom_codes_and_team_names_are_scoped`、`test_latest_ended_activity_uses_end_sequence_when_timestamps_match`、`test_active_activity_precedes_newer_preparing_activity`、`test_concurrent_start_requests_allow_only_one_active_activity`、`test_browser_app_errors_render_chinese_html_with_contextual_return_links`、`test_other_errors_in_own_classroom_keep_classroom_and_student_return_links`；驗證其他測試預期未變，並以 `.venv\Scripts\python.exe -m pytest` 執行全部測試通過（含 presence、CSV、Google 登入與 notes）。
- [x] 3.3 以示範模式一輪人工驗收（一位老師、甲乙兩個瀏覽器），逐項記錄觀察結果：
  1. 建立課堂，確認加入碼為五碼格式；甲組以小寫加首尾空白輸入加入碼成功加入。
  2. 建立活動 A，確認建立表單停用並顯示提示；直接結束準備中的 A。
  3. 建立活動 B，開始後甲組作答，結束 B。
  4. 乙組此時才加入，確認活動 A 顯示在「本堂歷史結果」、活動 B 顯示在目前活動區，且皆僅見勝組與本組資料。
  5. 下載 B 的 CSV；預覽 A 的 Notes 回填，確認全部題目略過。
  6. 關閉課堂，確認甲、乙學生頁只顯示「課堂已結束」及「加入其他課堂」按鈕，教師頁在線人數為 0。
  7. 再建立一間新課堂，確認舊瀏覽器未進入新課堂；按「加入其他課堂」回到加入頁。加入碼重用與舊加入證明行為由 1.1 自動測試涵蓋。
- [x] 3.4 執行 `openspec validate align-classroom-rules --strict`，確認規格與變更 artifacts 通過驗證。
