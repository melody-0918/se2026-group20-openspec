# Tasks

測試指令一律使用 `.venv\Scripts\python.exe -m pytest`。既有測試只允許修改 `tests/test_classroom_rules.py:333`，而且只有在無法保留 `refreshHistory(appliedVersion)` 字面時才改；其他既有測試若必須修改，先停下來回報。不修改 `guided_notes/notes*.py`、`results_csv.py`、`google_login.py`、`auth.py`、`config.py`、`templates/login.html`。

## 1. 資料表與低層講評狀態（design D1、D2、D3）

- [x] 1.1 在 `guided_notes/db.py` 的 SCHEMA 新增 `classroom_discussions` 與 `classroom_discussion_cards`（`CREATE TABLE IF NOT EXISTS`，`SCHEMA_VERSION` 不變）。驗證：新增的 `tests/test_discussion_wall.py` 有兩個測試，一個是新資料庫，另一個是先建立只有舊表的資料庫再執行 `init_db`，都斷言兩張表存在且舊資料保留。
- [x] 1.2 新增 `guided_notes/discussion_store.py`，只依賴 `sqlite3`／`json`，提供下列函式。驗證：`.venv\Scripts\python.exe -m pytest tests/test_discussion_wall.py -k store` 通過。
  - `close_in_transaction(connection, classroom_id)`：不在交易中時拋出 `RuntimeError`；只在原本是開啟狀態時關閉、清空 payload 與 cards，並遞增 `version`。
  - `effective_wall(connection, classroom_id)`：只有 `status='open'`、課堂開放且沒有準備中或搶答中活動時，才回傳 payload；其他情況回傳 `None`。也要回傳目前版本，沒有資料時為 0。

## 2. 課堂流程自動撤牆（spec「課堂流程變動自動關閉講評牆」；design D4）

- [x] 2.1 在 `guided_notes/activities.py` 的 `create_activity`（INSERT 之後）、`_transition_activity` 的 `start` 分支、`close_classroom`（更新狀態之後）呼叫 `discussion_store.close_in_transaction`，都在既有交易內。`activities.py` 不匯入 `quiz` 或 `discussion`。驗證：2.2 通過，且 `grep -n "import" guided_notes/activities.py` 沒有 `quiz`／`discussion` 字樣（`discussion_store` 除外）。
- [x] 2.2 在 `tests/test_discussion_wall.py` 新增自動撤牆測試。驗證：`.venv\Scripts\python.exe -m pytest tests/test_discussion_wall.py -k auto_close` 通過。
  - 建立新活動後講評關閉、版本加一，該活動結束後講評也不會再出現。
  - 以 SQL 插入準備中活動後開始它，講評關閉。
  - 關課後學生狀態只有 `classroom_ended`。
  - 講評原本就關閉時，撤牆不遞增版本。
- [x] 2.3 仿照 `test_concurrent_creates_allow_only_one_activity`，以 `threading.Barrier` 讓發布與建立活動、發布與關課同時執行。驗證：`.venv\Scripts\python.exe -m pytest tests/test_discussion_wall.py -k concurrent` 通過，最終狀態不會是講評有效開啟且有未結束活動或已關課。

## 3. 教師講評 API（spec「教師挑選…候選答案」「教師預覽並發布…」「舊分頁…」「教師關閉講評」「講評操作限該課程教師」「講評不改變結果資料」；design D5–D7）

- [x] 3.1 新增 `guided_notes/discussion.py`（Blueprint `discussion`），並在 `guided_notes/__init__.py` 以 `url_prefix="/discussion"` 註冊。驗證：`.venv\Scripts\python.exe -m pytest tests/test_foundation.py` 仍通過，且 `app.url_map` 含 `/discussion/api/...` 路由。
- [x] 3.2 實作 `GET /discussion/api/classrooms/<cid>/activities/<aid>/candidates`：以 `quiz._results_for_activity` 取得各題 `is_current` 答案，回傳 `submission_pk`、組名、小題標號與答案。驗證：`-k candidates` 的測試通過。
  - 重送後只列出最後受理的答案。
  - 題組候選含所有小題。
  - 無人作答的題目候選為空。
  - 未結束活動、他堂活動、課堂有未結束活動、已關課時回傳 design D7 的錯誤代碼。
- [x] 3.3 實作 `build_payload` 與 HMAC 排序（`current_app.config["SECRET_KEY"]`），以及 `GET .../preview`。驗證：`-k payload` 的測試通過。
  - payload 的鍵只有 D6 列出的欄位，遞迴檢查不含 `team`／`rank`／`sequence`／`submission`／`item_id` 等鍵，也不含任何組名字串。
  - 順序等於 HMAC 排序結果，並以 monkeypatch 讓 HMAC 順序與順位相反來驗證不沿用順位。
  - 示範模式下 `question_text` 為 `""`，不會出錯。
  - 正式模式（`notes_case` fixture）帶出題目全文。
- [x] 3.4 實作 `POST .../publish`：在 `immediate_transaction` 內依 design D4 重新檢查全部前提、比對 `expected_version`、寫入 payload_json 與 cards、遞增版本。驗證：`-k publish` 的測試通過。
  - 發布後的 payload 與預覽完全相同。
  - 再次發布整批取代 cards。
  - 空選取、重複選取、超過 26 份、非 `is_current`、不屬於該題時回 `DISCUSSION_SELECTION_INVALID`。
  - 版本不符時回 409 `DISCUSSION_STALE`，訊息為「講評已在其他分頁更新，請重新整理」，內容不變。
  - `state_version` 不變。
- [x] 3.5 實作 `POST .../close`（比對 `expected_version`；原本就關閉時回成功且版本不變）與 `GET /discussion/api/classrooms/<cid>`（教師狀態，含標記與組名對應）。驗證：`-k close` 的測試通過，舊版本關閉時回 `DISCUSSION_STALE`。
- [x] 3.6 權限測試。驗證：`-k permission` 的測試通過。
  - 只持有學生證明的 client 與未登入 client 呼叫四類 API 都回 401 `TEACHER_REQUIRED`。
  - 其他教師呼叫回 404 `RESOURCE_NOT_FOUND`。
  - 以上回應都不含組名或答案。
  - POST 不帶 CSRF 時回 400，講評不變。
- [x] 3.7 結果不變測試。驗證：`-k results_unchanged` 的測試通過。
  - 發布、替換、關閉前後 `quiz_submissions`／`quiz_answers` 的內容相同。
  - `get_activity_results`、CSV 下載、`get_ended_snapshot` 的輸出也相同。

## 4. 學生端回應暫停具名結果（spec quiz／activities MODIFIED、「學生講評牆只顯示匿名內容」；design D7）

- [x] 4.1 修改 `guided_notes/quiz.py` 的 `student_quiz_state`。驗證：`-k student_state` 的測試通過。
  - 先呼叫 `discussion_store.effective_wall`，回應加上 `discussion: {version, open, content}` 與 `results_paused`。
  - 講評開啟時 `submissions` 回 `[]`。
  - 課堂關閉時回應維持 `{"classroom_ended": True}`。
- [x] 4.2 修改 `student_history`：講評開啟時回 `results_paused: true`、`activities: []`；未開啟時加上 `results_paused: false`，其餘不變。驗證：`-k history_paused` 的測試通過，且 `.venv\Scripts\python.exe -m pytest tests/test_classroom_rules.py tests/test_quiz.py` 全部通過、未修改。
- [x] 4.3 端到端回應測試：兩組完成單題與題組活動並結束，教師發布同一題兩份答案（含一份非勝組）。驗證：`-k student_view` 的測試通過。
  - 兩組學生取得相同的 `discussion.content`。
  - 學生的 state 與 history JSON 字串都不含任一組名、`team_id`、`rank`、`is_winner`、`submission_id`。
  - 關閉後兩組都恢復 D06 欄位。
  - 教師的 `/quiz/api/classrooms/<cid>/activities/<aid>/state` 不受影響。

## 5. 教師課堂頁講評區（spec「教師預覽並發布…」「舊分頁…」「教師勾選草稿…」；design D8）

- [x] 5.1 在 `guided_notes/templates/activities_classroom.html`（課堂開放時）新增「挑選匿名講評」區塊，依序為：選已結束活動 → 抓候選 → 選題 → 勾選（顯示組名；無人作答的題目標示且不能發布） → 預覽卡片 → 「顯示到學生畫面」，另有「關閉講評」和「目前公開中」區塊。
  - 發布與關閉使用 `fetch` POST JSON，帶 `X-CSRF-Token` 與 `expected_version`，成功後就地更新。
  - `DISCUSSION_STALE` 時顯示「講評已在其他分頁更新，請重新整理」。
  - 既有的 `state_version` 輪詢與 reload 程式不變。
  - 驗證：5.3 通過。
- [x] 5.2 以 `sessionStorage`（key 為 `discussion-draft:<classroom_id>`）暫存草稿，讀寫都包 `try/catch`，還原時丟棄不在候選清單的項目。驗證：5.3 的樣板斷言，以及人工驗收 (2)。
- [x] 5.3 在 `tests/test_discussion_wall.py` 新增教師頁樣板測試。驗證：`-k teacher_page` 的測試通過，且 `tests/test_classroom_rules.py`、`tests/test_online_presence.py` 既有的教師頁斷言仍通過。
  - 頁面含三個介面文字與 `/discussion/api/` URL。
  - 頁面含 `X-CSRF-Token`、`discussion-draft:`、`sessionStorage` 的 `try` 包裝，以及 stale 提示文字。
  - 已關課的課堂頁沒有講評區。

## 6. 學生頁講評牆與暫停顯示（spec「學生講評牆只顯示匿名內容」「學生講評牆連線中斷時隱藏內容」、quiz／activities MODIFIED；design D9）

- [x] 6.1 在 `guided_notes/templates/activities_student.html` 新增標題為「答案講評」的區塊。
  - `refresh()` 依 `discussion` 呈現或隱藏，並以 `appliedDiscussionVersion` 忽略較舊的回應。
  - 卡片全部用 `textContent` 建立。
  - `question_text` 為空時只顯示題號。
  - 在 `static/app.css` 為講評卡片設定 `white-space: pre-wrap`。
  - 驗證：6.4 通過。
- [x] 6.2 `results_paused` 為 true 時，清空各題結果行，並在活動區與歷史區顯示「老師正在講評，結果暫停顯示」。保留 `refreshHistory(appliedVersion)` 的呼叫字面，在函式內把快取 key 改為 `state_version` 加 `appliedDiscussionVersion`。驗證：6.4 通過，且 `tests/test_classroom_rules.py:333` 未修改仍通過。
- [x] 6.3 實作連線中斷處理：記錄最後一次成功取得含 `discussion` 的 quiz 回應時間；以獨立的每秒計時器在達 3 秒時隱藏卡片，並顯示「連線中斷，等待恢復」；恢復後只依新回應重畫。驗證：6.4 的樣板斷言，以及人工驗收 (6)。
- [x] 6.4 在 `tests/test_discussion_wall.py` 新增學生頁樣板測試。驗證：`-k student_page` 的測試通過，且 `tests/test_quiz.py`、`tests/test_activities.py`、`tests/test_classroom_rules.py`、`tests/test_online_presence.py` 既有的學生頁字串斷言全部通過、未修改。
  - 頁面含「答案講評」、暫停提示、連線中斷提示、`appliedDiscussionVersion`、`refreshHistory(appliedVersion)`。
  - 卡片不使用 `innerHTML`。

## 7. 整合檢查

- [x] 7.1 執行完整測試並確認禁止修改的檔案沒有變動。驗證：`.venv\Scripts\python.exe -m pytest` 全部通過，且 `git diff --stat -- guided_notes/notes.py guided_notes/notes_format.py guided_notes/notes_sheets.py guided_notes/notes_store.py guided_notes/notes_writeback.py guided_notes/results_csv.py guided_notes/google_login.py guided_notes/auth.py guided_notes/config.py guided_notes/templates/login.html` 沒有輸出；`git diff --stat -- tests/` 只顯示新增的 `tests/test_discussion_wall.py`（必要時加上第 333 行的修改）。
- [x] 7.2 執行 `openspec validate add-anonymous-discussion-wall --strict`。驗證：沒有錯誤。
- [x] 7.3 人工驗收（老師用 Chrome 一般視窗、甲組用 Chrome 無痕、乙組用 Edge InPrivate）。驗證：以下每項都通過，結果記錄在本項下方（不需截圖，不在 `docs/verification/` 新增檔案）。
  - (1) 兩組完成單題與題組活動並結束；教師選同一題兩份答案（含一份非勝組），預覽後發布，兩組 5 秒內看到相同的匿名卡片，沒有組名、順位、勝組。
  - (2) 只勾選不發布，學生畫面不變；教師頁因學生加入而重整時，勾選仍在。
  - (3) 換題或換答案再發布，學生畫面整批更新；關閉後學生恢復原本的結果顯示。
  - (4) 講評中學生的本活動結果與歷史結果顯示「老師正在講評，結果暫停顯示」；教師結果與 CSV 不受影響。
  - (5) 開兩個教師分頁，在 A 分頁發布後，從 B 分頁送出 → 顯示「講評已在其他分頁更新，請重新整理」。
  - (6) 學生 F12 → 網路 → 離線：約 3 秒內講評卡片隱藏並顯示連線中斷；恢復後顯示最新狀態。
  - (7) 建立新活動後講評牆自動撤下，重新整理也不會出現；關課後學生只看到「課堂已結束」。
  - 驗收結果（使用者人工驗收，全部通過）：
    - (1) 通過：選同一題甲、乙兩組答案（含非勝組）預覽後發布，兩組 5 秒內看到相同的「答案 A／B」匿名卡片，沒有組名、順位、勝組。
    - (2) 通過：只勾選不發布，學生畫面不變；有新組加入使教師頁重整後，勾選仍在。
    - (3) 通過：換題再發布，學生畫面整批更新；關閉講評後學生恢復勝組與本組結果。
    - (4) 通過：講評中學生本活動結果與本堂歷史結果顯示「老師正在講評，結果暫停顯示」；教師結果與 CSV 照常。
    - (5) 通過：兩個教師分頁，A 分頁發布後從 B 分頁發布，顯示「講評已在其他分頁更新，請重新整理」，學生畫面維持 A 分頁內容。
    - (6) 通過：學生離線約 3 秒後卡片隱藏並顯示「連線中斷，等待恢復」；離線期間教師關閉講評，恢復後不再出現舊卡片。
    - (7) 通過：建立新活動後講評牆自動撤下，F5 不再出現；關課後學生只看到「課堂已結束」。
- [ ] 7.4 （執行者：組員 A，需要 notes 的 Google Sheets 授權，在組員 A 的電腦執行）以兩份不同版面的 Guided Notes（含單題與題組）分別建立活動並講評，題目全文與小題標號正確；該活動的「預覽回填講義」內容與講評前相同。
  - 待組員 A 驗收，於 PR 中追蹤。

## Workflow follow-up

- verify：執行 openspec verify，確認實作與本 change 一致。
- sync：同步 delta specs 到主規格。`discussion-wall` 為新 capability，sync 後主規格的 Purpose 必須是 delta 中的 Purpose 文字，不可留 TBD。
- archive：封存本 change。
- 由組員自行 commit。
- 發 PR。
- 另一位組員審查。
- 合併。
