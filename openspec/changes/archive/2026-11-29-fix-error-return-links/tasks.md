# Tasks

## 1. 錯誤頁返回連結

- [x] 1.1 在 `guided_notes/__init__.py` 的 `handle_app_error` 中，於學生端點分支之後、課程列表／`course_id`／`classroom_id` 分支之前，新增 `RESOURCE_NOT_FOUND` 分支，返回 `/teacher` 並標示「返回教師首頁」；驗證：1.2、1.3 的新測試通過，且既有 `test_browser_app_errors_render_chinese_html_with_contextual_return_links` 仍通過。
- [x] 1.2 在 `tests/test_activities.py` 新增測試：教師 A 登入後開啟教師 B 的課堂控制頁與課程頁網址，以及不存在的課堂與課程網址，斷言狀態碼 404、HTML 含 `RESOURCE_NOT_FOUND` 與「返回教師首頁」、含 `href="/teacher"`，且不含連回該課堂／課程網址的返回連結；驗證：`.venv\Scripts\python.exe -m pytest tests/test_activities.py -k return` 通過。
- [x] 1.3 在同一測試檔新增（或擴充既有）測試：教師在自己課堂觸發 `ACTIVITY_ALREADY_ACTIVE` 與 `CLASSROOM_CLOSED`，斷言返回連結仍為「返回課堂控制頁」並指向該課堂；學生加入頁錯誤仍指向 `/activities/join`；驗證：同上 pytest 指令通過。
- [x] 1.4 確認 notes 錯誤頁規則未受影響；驗證：`.venv\Scripts\python.exe -m pytest tests/test_activities.py -k notes_pages_render_html_errors` 與完整 `.venv\Scripts\python.exe -m pytest` 全數通過。

## 2. 人工驗收

- [x] 2.1 以兩個教師帳號（分別在兩個瀏覽器視窗登入）互開對方的課堂控制頁與課程頁網址，確認錯誤頁顯示 `RESOURCE_NOT_FOUND`，按「返回教師首頁」可回到 `/teacher` 教師首頁；驗證：人工操作並記錄結果。

## Workflow follow-up

- verify：執行 openspec verify 確認實作符合 proposal、specs、design 與 tasks。
- sync：將 delta spec 同步到 `openspec/specs/activities/spec.md`。
- archive：archive 此 change。
- commit：由組員自行 commit。
- 發 PR：由功能分支對 main 發 PR。
- 組員審查：由另一位組員審查 PR。
- 合併：審查通過後合併。
