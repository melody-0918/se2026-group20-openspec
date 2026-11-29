# Proposal

## Why

教師目前可以匯入及保存講義版本，但無法從日常清單移除已停用的講義。新增整份講義的刪除操作，讓教師整理課程內容，同時保留既有活動的教學紀錄與回填能力。

## What Changes

- **雙組對齊，SpecKit 008 User Story 3、FR-013–015**　教師可從自己的課程選擇一份講義，確認名稱、全部版本及影響後刪除。取消不變更資料。確認後，該 `import_id` 的所有版本都從一般講義清單、加入課程選項及新活動選項消失。
- **雙組已確認，D04、D11、D15；SpecKit 008 FR-015、FR-017**　驗證教師、課程及講義歸屬，保護確認請求，並在伺服器拒絕舊頁面直接加入或使用已刪講義。刪除和建立活動競態採明確先後順序，保留先成功建立的活動及其固定版本。
- **作業 R10 與雙組已確認 D06、D07、D09、D10、D11、D19；SpecKit 008 FR-014**　既有活動仍可讀取原版題目全文與小題標號，繼續搶答、結算、匯出 CSV、匿名講評與回填。刪除操作不修改 Google Sheets 原檔或既有活動資料。
- **雙組對齊，SpecKit 008 FR-015**　刪除前發起的舊預覽不得讓被刪識別碼重新出現。教師在刪除後明確重新匯入同一來源分頁並確認保存時，建立新 `import_id`。
- **本組自行決定**　採 `import_id` 層級軟刪除、相容性附加遷移及既有 CSRF 機制。未刪除的版本、教師、課程與活動沿用原資料。

## Capabilities

### New Capabilities

### Modified Capabilities

- `guided-notes` — 增加刪除整份講義、一般清單隱藏、歷史版本保留及同源重新匯入的規則。
- `activities` — 增加課程加入與建立新活動的選用限制，以及與刪除競態的先後規則。

## Impact

- Notes 負責刪除流程、講義清單、新舊預覽與版本歸屬。Activities 接入選用限制及建立活動交易。Quiz、CSV、匿名講評及回填需驗證仍能依既有權限讀取活動固定版本。
- 規劃基底為已合併 Google Picker PR #19 的 `main`（`a3a9646`）。實作改用已合併匿名答案講評牆 [PR #20](https://github.com/melody-0918/se2026-group20-openspec/pull/20) 的 `main`（`e6bf6b0`），驗證共用資料庫、活動建立交易、匿名講評與回填入口。
- 行為依據為 [SpecKit 008 User Story 3 與 FR-013–015](https://github.com/Afra0704/se2026-group20-speckit/blob/master/specs/008-teacher-course-workspace/spec.md)。

## Out of Scope

- 刪除單一版本、回收桶與還原介面、永久清理歷史資料。
- 刪除課程、課堂、活動或 Google Sheets 原檔與分頁。
- 變更 Google OAuth、講義格式、Quiz 結算、CSV 格式、講評牆公開規則或回填寫入規則。
