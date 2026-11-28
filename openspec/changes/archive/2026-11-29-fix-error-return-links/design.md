# Design

## Context

- `guided_notes/__init__.py` 的 `handle_app_error` 依序判斷返回連結：notes 頁 → 學生端點（`activities.student_join`、`activities.student_join_page`、`activities.student_page`）→ 課程列表端點 → 網址含 `course_id` 返回課程頁 → 網址含 `classroom_id` 返回課堂控制頁 → 其他返回首頁。判斷只看網址參數，不看錯誤代碼。
- `activities._not_found()` 對「他人的資源」與「不存在的資源」一律回 `RESOURCE_NOT_FOUND`（404），以免洩漏資源是否存在（D04）。因此 `/activities/teacher/classrooms/<id>`、`/activities/teacher/courses/<id>` 遭拒時，返回連結會指回同一個網址。
- 教師首頁為 `pages.teacher_home`（`/teacher`），由 `teacher_required` 保護，未登入時導向登入頁。
- 既有測試 `tests/test_activities.py::test_browser_app_errors_render_chinese_html_with_contextual_return_links` 已驗證 `ACTIVITY_ALREADY_ACTIVE` 返回課堂、學生錯誤返回 `/activities/join`。

## Goals / Non-Goals

**Goals:**
- 教師頁面 `RESOURCE_NOT_FOUND` 錯誤頁的返回連結指向 `/teacher`，讓教師離得開錯誤頁。
- 其他錯誤代碼、學生頁、notes 頁的返回規則保持不變。

**Non-Goals:**
- 不改錯誤代碼、訊息、狀態碼、授權邏輯或 JSON 錯誤格式。
- 不調整錯誤頁模板版面。

## Decisions

1. **在學生端點分支之後、課程列表／`course_id`／`classroom_id` 分支之前，新增 `error.code == "RESOURCE_NOT_FOUND"` 分支**，回傳 `url_for("pages.teacher_home")` 與標籤「返回教師首頁」。
   - 放在學生分支之後：學生端點即使遇到 `RESOURCE_NOT_FOUND` 仍走「返回學生加入頁」。
   - 放在 notes 分支之後：notes 頁既有規則完全不受影響（notes 本身使用 `COURSE_FORBIDDEN`）。
   - 替代方案：在 `course_id`／`classroom_id` 分支內各自加判斷——邏輯重複，且容易漏掉其他未來的教師路由，不採用。
   - 替代方案：返回課程列表 `/activities/teacher/courses`——使用者要求回教師首頁，且首頁是教師所有入口的起點，不採用。
2. **以錯誤代碼判斷而非查詢所有權**：錯誤頁處理不再額外查資料庫判斷該資源是否屬於目前教師；`RESOURCE_NOT_FOUND` 本身已代表「此教師無法存取」，簡單且不洩漏資訊。

## 與其他模組的介面

- 輸入：activities 拋出的 `AppError(code, message, status_code)`、Flask `request.endpoint` 與 `view_args`。
- 輸出：`error.html` 的 `return_url`、`return_label`；HTTP 狀態碼沿用 `error.status_code`。
- 錯誤代碼：本次只新增 `RESOURCE_NOT_FOUND` 的返回規則；`ACTIVITY_ALREADY_ACTIVE`、`ACTIVITY_NOT_PREPARING`、`ACTIVITY_NOT_ACTIVE`、`CLASSROOM_CLOSED`、`CATALOG_NOT_FOUND`、`CATALOG_NOT_IN_COURSE` 等維持既有規則；notes 的 `COURSE_FORBIDDEN` 不變。
- quiz、notes 模組的函式介面不變。

## 機敏設定

本次不新增任何設定、密碼、金鑰或 OAuth 檔案；既有 OAuth 檔、教師密碼與 secret key 仍以環境變數指定 repo 外路徑，不進入 repo。

## Risks / Trade-offs

- [在自己課堂操作不存在的活動 ID（例如 `.../activities/<不存在>/start`）也回 `RESOURCE_NOT_FOUND`] → 返回連結會改為教師首頁而非該課堂。屬罕見的手動改網址情境，教師仍可從首頁回到課堂，接受此取捨。
- [未來新增的學生端點若未列入學生端點集合] → 可能誤顯示「返回教師首頁」；由既有學生錯誤測試把關，新增學生端點時須一併更新集合。
