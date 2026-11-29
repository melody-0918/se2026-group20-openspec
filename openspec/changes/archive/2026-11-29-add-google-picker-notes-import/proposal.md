# Proposal

## Why

課程講義管理目前只能貼 Google Sheets 連結，Notes 的 Desktop 憑證由應用共用。加入 Google Drive 選檔後，教師需要從自己的帳號選檔，並由同一位教師的授權完成後續匯入與回填。

## What Changes

- **R02、R11／D05、D10、D15、D19；D21（依本次確認採用 008 的匯入範圍）**　課程講義管理提供「＋匯入講義」，展開 Google Picker 與貼連結入口。Google 教師可選一份原生 Google Sheets，兩入口共用分頁單選、命名、動態辨識、全文預覽與確認保存。D17 沿用現有預設，可採分頁名稱或由教師自訂。
- **D20、D21（參考 SpecKit 007／008；本次確認）**　教師身分沿用既有 Google 登入。Google 教師透過獨立授權取得本人 Sheets 讀寫權限，供兩入口與既有回填使用。Picker 另使用專用 Web OAuth client 與檔案範圍授權，兩條授權分開驗證及管理。
- **R01／D04、D15、D21**　核對授權、選檔、預覽與保存屬於發起的教師及課程。取消、失效、錯帳號或跨課程時提供明確重試方式，保留原教師登入與既有版本。
- **R10、R11／D07、D09、D10、D11、D14**　沿用勝組、固定版本、回填預覽、確認、來源重檢及回讀。帳密教師保留既有 Desktop OAuth、貼連結與回填。所有既有教師、課程、活動與講義資料均保留。

## Capabilities

### New Capabilities

### Modified Capabilities

- `guided-notes` — 加入雙入口、課程內的選檔授權與個別教師 Sheets 存取，保留原匯入與回填規則。
- `teacher-google-login` — 更新登入與講義授權的交界確認情境。教師登入維持現有身分契約與權限範圍。

## Impact

- Notes Blueprint、講義管理模板、Picker 前端與取得 Sheets client 的接點。沿用共用課程授權及 CSRF。
- 以附加資料表保存授權與匯入流程，並以 repo 外金鑰保護憑證。需規劃 Google Cloud 設定與真人驗收，保留既有登入及 Desktop 設定。涉及共用 SQLite 或教師 session 的接點需和 B 核對。
- 參照 [SpecKit 007 設計](https://github.com/Afra0704/se2026-group20-speckit/blob/b4259817e954bad2717730278e54113940090155/specs/007-google-teacher-login/plan.md)、[SpecKit 008 規格](https://github.com/Afra0704/se2026-group20-speckit/blob/b4259817e954bad2717730278e54113940090155/specs/008-teacher-course-workspace/spec.md) 及 [008 設定與驗收指南](https://github.com/Afra0704/se2026-group20-speckit/blob/b4259817e954bad2717730278e54113940090155/specs/008-teacher-course-workspace/quickstart.md)。

## Out of Scope

- 課程工作區全面重排、講義刪除、課程／課堂刪除、Drive 上傳、多檔批次選擇、自動或直接回填。
- 舊帳密帳號與 Google 帳號綁定、重新分配既有資料、變更教師登入流程或學生加入方式。
- 變更 Quiz、Activities、CSV 的業務邏輯或既有課程清單及結算資料契約。
