# Tasks

## 1. 教師課堂頁預覽回填講義（SpecKit Issue #19 C1-A）

- [x] 1.1 在 `guided_notes/templates/activities_classroom.html` 已結束活動的 `button-link-group` 內新增表單：POST 到 `notes.writeback_preview`（`course_id=classroom.course_id`），帶入 `csrf_token` 與 `activity_id` 隱藏欄位，按鈕文字為「預覽回填講義」。保留既有的「回填至此課程的 Guided Notes」連結與活動識別碼文字。驗證：1.2 的測試通過。
- [x] 1.2 在 `tests/test_classroom_rules.py` 新增測試，驗證：`.venv\Scripts\python.exe -m pytest tests/test_classroom_rules.py -k writeback_preview_button` 通過。
  - 已結束活動有指向 `/notes/courses/<course>/writeback/preview` 的表單，含該活動的 `activity_id` 與 `csrf_token`。
  - 準備中與搶答中的活動沒有這個表單。
  - 既有連結與活動識別碼文字仍在。
- [x] 1.3 在同一測試檔新增整合測試，使用 `notes_case` fixture，並設定 `NOTES_ENDED_SNAPSHOT = quiz.get_ended_snapshot`。
  - 從課堂頁 HTML 取出表單的 action 與欄位後 POST（不加 JSON 標頭）。
  - 斷言回應 200，HTML 含該活動的 `activity_id`、回填預覽，以及無勝組題目的略過題數。
  - 驗證：`.venv\Scripts\python.exe -m pytest tests/test_classroom_rules.py -k writeback_preview_button` 通過，且 `git diff --stat -- guided_notes/notes*.py guided_notes/results_csv.py` 沒有輸出。

## 2. 學生送答結果未知時重試原操作（SpecKit Issue #18）

- [x] 2.1 修改 `guided_notes/templates/activities_student.html` 的 `submitForm`，依 design D2 實作：每題的 `pending` 與送出中旗標、10 秒 `AbortController` 逾時、確定成功／確定被拒絕／結果未知三種分類。
  - 結果未知時顯示「無法確認是否送出成功，請按『重試』」，按鈕改為「重試」，欄位保持可編輯。
  - 重試只送 `pending` 的送出識別碼與答案，不讀取也不改寫欄位。
  - 確定後清除 `pending`，按鈕回到「送出答案」。
  - 不修改輪詢、在線狀態與歷史結果的既有程式片段。
  - 驗證：2.3 的測試通過，且 `tests/test_quiz.py`、`tests/test_online_presence.py` 既有的樣板斷言仍通過。
- [x] 2.2 在 `setPhase('ended')` 時，清除處於結果未知的 `pending`，並在該題提示「活動已結束；是否送出以本題結果的『你的答案』為準」。驗證：2.3 的樣板測試含此提示文字。
- [x] 2.3 在 `tests/test_classroom_rules.py` 新增測試，驗證：`.venv\Scripts\python.exe -m pytest tests/test_classroom_rules.py -k unknown_submission` 通過。
  - 學生頁樣板含未知提示、「重試」、`AbortController`、`pending` 重送與活動結束提示。
  - 伺服器端：同組同題以相同送出識別碼與原答案，在之後以新識別碼換答、以及活動結束後重送，都回 `replayed: true` 且原順位不變。
  - 以相同識別碼搭配不同答案重送回 `SUBMISSION_ID_REUSED`。

## 3. 同一瀏覽器同堂單一組別（SpecKit Issue #17（本組最小版本））

- [x] 3.1 在 `guided_notes/activities.py` 依 design D3 修改 `join_classroom`：新增選填參數 `current_token`，在交易內、建立組別前檢查現有證明。
  - 同組時不寫入任何資料並回傳 `(None, classroom_id)`。
  - 不同組時丟出 `TEAM_ALREADY_JOINED`（409），訊息含原組名。
  - 修改 `student_join`：傳入 cookie；token 為 `None` 時只導向學生頁、不設定 cookie。
  - 驗證：3.3 的測試通過，且 `tests/test_activities.py::test_classroom_codes_and_team_names_are_scoped` 與 `tests/test_classroom_rules.py::test_closed_code_is_reused_and_old_proof_and_presence_stay_with_old_classroom` 未修改且仍通過。
- [x] 3.2 在 `guided_notes/__init__.py` 的 `handle_app_error` 中，於學生端點分支之前新增 `TEAM_ALREADY_JOINED` 分支，返回 `/activities/student` 並標示「返回學生頁」。驗證：3.3 的測試通過，且既有的學生加入頁錯誤返回測試（`CLASSROOM_NOT_JOINABLE` 仍指向 `/activities/join`）仍通過。
- [x] 3.3 在 `tests/test_classroom_rules.py` 新增以 HTTP client 進行的測試，驗證：`.venv\Scripts\python.exe -m pytest tests/test_classroom_rules.py -k same_browser` 通過。
  - 同一 client 以甲組加入後再加入同堂乙組：409，HTML 含 `TEAM_ALREADY_JOINED`、「返回學生頁」與 `href="/activities/student"`；組別數與證明數不變；學生狀態仍為甲組。
  - 再加入同堂甲組（含大小寫或空白不同）：302 到學生頁，回應沒有設定證明 cookie，證明數與 `state_version` 不變。
  - 偽造 cookie 正常加入。
  - 關課並重用加入碼後，以舊 cookie 加入新課堂正常加入。

## 4. 整體回歸

- [x] 4.1 執行完整測試並檢查不允許修改的範圍。驗證：
  - `.venv\Scripts\python.exe -m pytest` 全數通過。
  - `git diff --stat -- tests/` 只顯示 `tests/test_classroom_rules.py`，且其中只有新增的測試。
  - `git diff --stat -- guided_notes/notes*.py guided_notes/results_csv.py guided_notes/db.py guided_notes/google_login.py` 沒有輸出。
  - `openspec validate align-speckit-confirmed-rules --strict` 通過。

## 5. 人工驗收

- [x] 5.1 以 `flask run` 啟動 app，一個瀏覽器視窗以教師登入，另一個視窗當學生，依序執行以下步驟並記錄結果：
  - (a1) 示範模式（`GUIDED_NOTES_DEMO_CATALOG=1`）：教師在課堂頁按已結束活動的「預覽回填講義」，進入講義管理頁，活動識別碼已自動帶入、不需手動輸入；頁面顯示該活動的回填預覽，或 notes 既有的錯誤訊息（示範講義沒有真實試算表來源，屬預期）。
  - (b) 學生在 F12 → 網路 → 離線狀態下送出某題，畫面顯示結果未知與「重試」；修改欄位後切回線上按「重試」，教師頁顯示送出成功的是原答案，學生畫面保留編輯中的文字。
  - (c) 重試成功後，學生用欄位上的新內容再送出，送出成功，教師頁顯示新答案。
  - (d) 學生瀏覽器已加入甲組，再以同一加入碼加入乙組，被拒絕並顯示中文錯誤；按「返回學生頁」後仍為甲組。
  - (e) 再以同一加入碼加入甲組，回到學生頁，仍為甲組。
  - (f) 教師關課後開一間新課堂，同一學生瀏覽器以新課堂的加入碼加入，正常加入。
- [ ] 5.2 （執行者：組員 A，需要 notes 的 Google Sheets 授權，在組員 A 的電腦執行）(a2) 真實 Guided Notes：使用「題組＋單題」版面且含無人作答題目的講義建立活動並結束，教師在課堂頁按該活動的「預覽回填講義」，看到該活動的回填預覽，且無勝組題目被略過；驗證：人工操作並記錄結果。
  - 5.2 待組員 A 以真實 Guided Notes 驗收，於 PR 中追蹤。

## Workflow follow-up

- verify：執行 openspec verify，確認實作符合 proposal、specs、design 與 tasks。
- sync：將 delta spec 同步到 `openspec/specs/activities/spec.md` 與 `openspec/specs/quiz/spec.md`。
- archive：archive 此 change。
- commit：由組員自行 commit。
- 發 PR：由功能分支對 main 發 PR。
- 組員審查：由另一位組員審查 PR。
- 合併：審查通過後合併。
