# Proposal

## Why

教師開啟自己沒有權限（或不存在）的課堂或課程網址時，錯誤頁顯示 `RESOURCE_NOT_FOUND`，但「返回課堂控制頁」「返回課程頁」連回同一個無權限網址，按了仍停在錯誤頁，教師無法離開。此行為自 add-classroom-activity-phases 起即存在（`guided_notes/__init__.py` 的 `AppError` 錯誤頁處理依網址中的 `classroom_id`／`course_id` 決定返回連結），於人工驗收 Google 登入時以兩個教師帳號互開網址發現。

## What Changes

- 教師的 activities 瀏覽器頁面發生 `RESOURCE_NOT_FOUND` 時，錯誤頁的返回連結改為「返回教師首頁」，指向 `/teacher`。（本組自行決定）
- 學生頁面（加入頁、學生頁）的錯誤維持既有「返回學生加入頁」，不受錯誤代碼影響。（本組自行決定，維持既有行為）
- 教師頁面的其他錯誤代碼（例如在自己課堂發生 `ACTIVITY_ALREADY_ACTIVE`、`CLASSROOM_CLOSED`）維持既有返回連結「返回課堂控制頁」「返回課程頁」，因為教師仍可回到該頁處理。（本組自行決定，維持既有行為）
- notes 頁面既有返回規則（`COURSE_FORBIDDEN` 返回課程列表、其他錯誤返回已授權課程的講義管理頁）不變。（D04、D15；維持既有需求）
- 新增自動測試：教師 A 開啟教師 B 的課堂與課程網址時，返回連結指向 `/teacher`；教師在自己課堂發生其他錯誤時，返回連結仍指向該課堂。

## Out of Scope

- 不改變錯誤代碼、錯誤訊息、HTTP 狀態碼或授權判斷；他人與不存在的資源仍以相同 `RESOURCE_NOT_FOUND` 回應，不洩漏資源是否存在。（D04）
- 不改變 `/api/` 路徑與 notes JSON 請求的 JSON 錯誤格式。
- 不修改 notes 頁面的返回規則及 notes 頁自行顯示的操作結果。
- 不修改學生頁面的錯誤返回規則。
- 不調整錯誤頁版面、樣式或文案（除新增「返回教師首頁」標籤外）。
- 不改寫既有 Requirement；本次僅以 ADDED Requirement 補充。
- 此為錯誤頁導覽修正，不涉及兩組共同功能規則，不需更新共同需求文件。

## Capabilities

### New Capabilities

（無）

### Modified Capabilities

- `activities`：新增「教師頁面資源不存在錯誤返回教師首頁」需求（ADDED Requirement），規範 activities 教師瀏覽器頁面在 `RESOURCE_NOT_FOUND` 時的返回連結；既有需求不改寫。

## Impact

- 程式：`guided_notes/__init__.py` 的 `handle_app_error` 返回連結判斷。
- 測試：`tests/test_activities.py` 新增錯誤頁返回連結測試。
- 無 API、資料庫、相依套件或設定變更。
