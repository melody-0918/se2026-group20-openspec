# Design

## Context

動機見 proposal.md 的 Why。與本次相關的現況：

- **回填預覽（#19）**：notes 的回填預覽路由是 `POST /notes/courses/<course_id>/writeback/preview`。
  - 需要表單欄位 `csrf_token` 與 `activity_id`。
  - 路由依序檢查：教師登入（未登入轉到 `/login`）、教師擁有該課程、活動屬於該課程、活動已結束。之後取得已結算快照，交由既有的回填流程產生預覽。
  - 預覽結果以 `notes.html` 呈現，並把 `activity_id` 回填到手動輸入框。
  - 課堂頁和 notes 頁使用同一個 session 的 CSRF token。
- **學生送答（#18）**：學生頁的 `submitForm` 每次都呼叫 `crypto.randomUUID()` 產生新的送出識別碼。
  - `fetch` 沒有例外處理，網路錯誤時畫面沒有任何提示。
  - 非 2xx 回應一律當作 JSON 解析，遇到 502 或 HTML 回應就會丟出例外。
  - 伺服器端的重播只在同組、同活動、同題、同送出識別碼時成立：查詢條件與 `UNIQUE (team_id, activity_id, question_id, submission_id)` 都限定這四個欄位。答案不同時回 `SUBMISSION_ID_REUSED`（409）。
  - 活動結束後，以相同識別碼重送已受理的提交仍回原受理結果。
- **加入課堂（#17）**：`join_classroom` 會在 `BEGIN IMMEDIATE` 交易內依序：找開放課堂、找或建組別、建加入證明、增加 `state_version`。
  - 加入證明以 cookie `guided_notes_join_proof`（path=/）保存，資料庫只存 token 的 SHA-256 雜湊。
  - 一個瀏覽器同一時間只會持有一份證明。

## Goals / Non-Goals

**Goals:**
- 三項行為都只改 activities、quiz 學生頁樣板與錯誤頁處理，伺服器端送答邏輯與 notes 程式不動。
- 自動測試能驗證的部分以 pytest 驗證；需要真實瀏覽器網路狀態的部分放在人工驗收。

**Non-Goals:**
- 不在輪詢中嘗試自動判斷未知結果。學生狀態 API 不提供送出識別碼，無法精確比對。
- 不為 #17 新增資料表或欄位。

## Decisions

### D1. #19 以表單 POST 到 notes 既有路由，不新增路由

在課堂頁已結束活動的 `button-link-group` 內新增一個 `<form method="post">`：
- `action` 為 `url_for('notes.writeback_preview', course_id=classroom.course_id)`。
- 隱藏欄位為 `csrf_token` 與 `activity_id`，按鈕文字為「預覽回填講義」。
- 表單只在 `activity.status == 'ended'` 的區塊內輸出。

替代方案：
- 在 activities 新增轉址路由，或用 GET 帶查詢參數預填。這需要修改 notes，或讓 GET 觸發讀取試算表，因此不採用。

介面：
- 輸入：`csrf_token`、`activity_id`。
- 輸出：`notes.html`，含 `writeback_review`、已略過題數與 `activity_id`。
- 錯誤：沿用 notes 既有的 `COURSE_FORBIDDEN`、`ACTIVITY_NOT_FOUND`、`RESULT_NOT_READY`、`NOTES_INTEGRATION_PENDING`、`SOURCE_PREVIEW_STALE` 等錯誤頁與返回連結。

返回與重新整理：
- 結果頁網址為 POST 網址。重新整理時瀏覽器會詢問是否重送；重送會以同一個 `activity_id` 重新產生預覽，不寫入試算表。
- 按「上一頁」會回到課堂頁。

本次不改動 notes 的題號、題組、填空格動態辨識與回填寫入邏輯。預覽與確認回填時仍由既有流程重新辨識來源並保護小題標號。

### D2. #18 在學生頁 JS 為每題保存待確認的送出

每個題目表單有一份待確認資料 `pending = {submissionId, answers}`，以及一個送出中的旗標。

送出流程：
1. 有 `pending` 時直接送 `pending`，不讀欄位，也不改寫欄位。沒有 `pending` 時從欄位讀取答案，產生新的 `crypto.randomUUID()`。
2. 送出前先設定 `pending`，並在送出中停用按鈕以避免重複點擊。欄位保持可編輯。
3. 以 `AbortController` 設定逾時：預設 10 秒，本組自行決定。
4. 依下表分類結果，之後再更新提示與按鈕。

| 分類 | 條件 | 處理 |
|---|---|---|
| 確定成功 | `response.ok` 且 body 的 `accepted === true`（含 `replayed`） | 清除 `pending`，顯示「答案已送出。」，按鈕文字回到「送出答案」 |
| 確定被拒絕 | 4xx，且 body 可解析為 `{error:{code,message}}` | 清除 `pending`，顯示 `error.message`（加上 `is-error`） |
| 結果未知 | `fetch` 丟出例外（含逾時 abort）、5xx、其他非 2xx、body 無法解析或格式不符 | 保留 `pending`，顯示「無法確認是否送出成功，請按『重試』」（加上 `is-error`），按鈕文字改為「重試」 |

- 有 `pending` 時，按 Enter 或按鈕都會送 `pending`。
- `setPhase('ended')` 時，處於結果未知的題目清除 `pending`，提示改為「活動已結束；是否送出以本題結果的『你的答案』為準」。既有程式本來就會停用按鈕。
- 切換到另一個活動時表單會重建，`pending` 也一併捨棄。

替代方案：
- 結果未知時鎖定欄位。這是 SpecKit 014 的新版規則，不在範圍內。
- 把 `pending` 存在 `sessionStorage`，跨重新整理保留。這超出 #18 確認範圍，不採用。

### D3. #17 在加入交易內先檢查現有證明

`join_classroom(join_code, team_name, current_token=None)` 新增一個選填參數，既有呼叫不受影響。在 `BEGIN IMMEDIATE` 交易內依序：
1. 依加入碼找開放課堂 R。找不到就回 `CLASSROOM_NOT_JOINABLE`，與現行相同。
2. 若有 `current_token`，以其雜湊查詢 `revoked_at IS NULL`、`classroom_id = R`、組別屬於 R 的證明，並取得該組的 `name_key`。
3. 找到證明時：
   - `name_key` 與請求相同：直接結束交易，不寫入任何資料，回傳「恢復」結果。
   - `name_key` 不同：丟出 `AppError("TEAM_ALREADY_JOINED", "此瀏覽器已加入本課堂的「{原組名}」，不能改加入其他組別。", 409)`。這一步在建立組別之前，所以不會留下空組別。
4. 沒找到證明時（沒有 cookie、偽造、已撤銷、屬於其他或已關閉課堂）：走既有流程。

回傳值：
- 新加入時回傳 `(token, classroom_id)`。
- 恢復時 token 欄位回傳 `None`。資料庫只存雜湊，無法也不得重新產生或回傳原 token。

`student_join` 的處理：
- 把 `request.cookies.get(PROOF_COOKIE)` 傳進 `join_classroom`。
- token 為 `None` 時只導向學生頁、不呼叫 `set_cookie`；否則照舊設定 cookie。
- 組名比對沿用 `_normalize_team_name`，因此「alpha」和「Alpha」屬於同一組。

錯誤頁：
- 在 `handle_app_error` 的學生端點分支之前，加入 `error.code == "TEAM_ALREADY_JOINED"` 的分支，返回 `url_for("activities.student_page")`，標示「返回學生頁」。
- 其他學生錯誤仍返回學生加入頁。

替代方案：
- 恢復時發一個新證明：會讓同一瀏覽器擁有多份證明，與「不建新證明」的決定衝突。
- 在 `student_join` 交易外先查證明：會與並行加入產生競態。

與其他機制的互動：
- **在線狀態**：恢復時沿用同一份證明，人數不會重複計算；拒絕時不碰證明。不改在線狀態的程式。
- **D22 加入碼重用**：舊證明綁的是已關閉課堂的 id，不會與重用加入碼的新課堂相符，所以會正常加入。

### D4. 測試策略

不新增套件，在 `tests/test_classroom_rules.py` 新增測試：

- **#19**：
  - 課堂頁 HTML 的已結束活動含指向 `/notes/courses/<course>/writeback/preview` 的表單、`activity_id` 與 `csrf_token` 隱藏欄位；未結束活動沒有這個表單；既有的連結與活動識別碼文字仍在。
  - 以 `notes_case` fixture 加上 `NOTES_ENDED_SNAPSHOT = quiz.get_ended_snapshot`，用課堂頁取得的欄位 POST，取得含該活動與略過題數的 HTML 預覽。
- **#18**：
  - 學生頁樣板含結果分類、`pending` 重送、逾時、未知提示與重試文字，以及活動結束時的提示片段。
  - 伺服器端：同一送出識別碼與原答案在換答、活動結束後重送都回 `replayed`；不同答案回 `SUBMISSION_ID_REUSED`。
- **#17**：
  - 以 HTTP client 測試同堂不同組被拒（409、錯誤頁含返回學生頁、組別與證明數不變、學生頁仍為甲組）。
  - 同堂相同組恢復（302 到學生頁、無 `Set-Cookie` 的證明、證明數與 `state_version` 不變）。
  - 偽造 cookie 正常加入，關課後加入重用加入碼的新課堂正常加入。

## Risks / Trade-offs

- [JS 行為無法以 pytest 直接執行] → 樣板片段測試加上伺服器端重播測試，並在人工驗收以 F12 離線模式實際操作。
- [逾時後原請求其實仍在伺服器處理] → 重試會等 `BEGIN IMMEDIATE` 取得鎖，之後看到既有提交就回 `replayed`，不會重複受理。
- [5xx 被當成結果未知，但伺服器可能已回滾] → 重試只會得到受理或明確結果，不會產生錯誤狀態，代價只是多按一次。
- [#17 最小版本的已知缺口]（換課堂後回原課堂可以換組；兩個沒有證明的分頁同時加入不同組都會成功） → 屬於 SpecKit #17 完整版範圍，已在 proposal 的 Out of Scope 列出。
- [機敏資料] → 本次不新增任何設定、金鑰或 OAuth 檔案。加入證明仍只以雜湊存入資料庫，錯誤訊息只含組名，不含 token。

## Migration Plan

無資料庫結構或設定變更，部署即生效；回滾只需還原程式碼。
