# Design

## Context

基底為 `a8d1cf3`。PR #14 以 Web OAuth 的 `openid email profile` 建立教師身分，SQLite 的 `teacher_google_identities` 保存正規化 issuer 與 subject，Flask session 保存本地教師識別。目前 `notes_sheets.py` 從全域 `NOTES_GOOGLE_*` 路徑取用 Desktop 憑證。現有 Notes 預覽及保存依教師和課程授權，回填再核對活動狀態、固定版本與 Quiz 快照。

## Goals / Non-Goals

- **Goals**　提供課程內的 Google Picker 與貼連結入口。Google 教師以自己的 Google 身分讀寫，保留帳密教師的 Desktop 授權與既有所有已保存資料。
- **Non-Goals**　課程工作區重排、講義移除、Drive 上傳、直接回填、帳號合併及修改 B 模組業務邏輯。

## Decisions

### 分開管理三種 OAuth 用途

| 用途 | Client、scope 與憑證 |
| --- | --- |
| 教師登入 | 沿用 `GUIDED_NOTES_GOOGLE_WEB_CLIENT_SECRETS` 與既有登入 callback。登入 scope 仍為 `openid email profile`，登入換得的 Google token 不保存。 |
| Google 教師 Sheets 讀寫 | 沿用 Web client 設定，以 Notes 專用的授權流程請求 OIDC 身分與 `spreadsheets`，採 offline access。本人且範圍足夠時，將 refresh token、必要 access token 與到期資訊以伺服器端加密保存。兩個匯入入口及既有回填皆使用此授權。 |
| Picker 選檔 | 新增同 Cloud project 的專用 Web application client，採 online-only，請求 `openid email profile drive.file`，並明確設定 `include_granted_scopes=false`。驗證實際回傳 scope 包含必要權限且落在窄權限 allowlist，才將短期 access token 交給 Picker。Picker 不要求或保存 refresh token。 |
| 帳密教師 Sheets 讀寫 | 沿用 `notes authorize-sheets`、`NOTES_GOOGLE_CLIENT_SECRETS` 與 `NOTES_GOOGLE_TOKEN` 的 Desktop 路徑，以及原本的貼連結、分頁選擇與回填行為。 |

Notes callback 與登入 callback 分開，綁定精確的本機 origin、redirect URI、用途和 client。兩種 Notes 授權都驗證 Google ID token 的簽章、issuer、client audience、expiry、nonce 與 subject，將正規化 `(issuer, sub)` 比對目前教師的既有身分。選帳提示只輔助操作。錯帳號、缺少 scope 或取消時保留原教師及原有效授權。Picker 驗證拒絕缺少或未知的實際範圍與廣域 Sheets／Drive scope，只接受定義明確的 OIDC scope 別名。

將 Web Sheets 憑證與短期 Picker 憑證按資料庫實例、教師、Google 身分、client 及用途隔離，並檢查加密內容與其歸屬。規劃使用成熟的認證加密（例如 SpecKit 的 Fernet），金鑰由 repo 外檔案提供，與 Flask secret 分開。沒有私有金鑰、金鑰不符或解密失敗時，關閉相應授權並提示處理，保留原密文與資料。Google 教師無授權時提示連接或重連，任何選檔、匯入及回填皆不借用 Desktop token。刷新只由伺服器的授權服務執行，使用有界 timeout、短交易與版本檢查，防止晚到 refresh 覆蓋新授權。Sheets 網路呼叫保持原流程的重試界線，不能因刷新或 SDK 重送而額外寫入已確認的批次。

OAuth client JSON、加密金鑰、token 資料庫、瀏覽器測試輸出及實際 API key 均放在 repo 外。Picker API key 由部署設定提供，只在所需頁面交給 SDK；限制可用網站來源及必要 API。App ID 為同專案 project number。後端只向經驗證的當前頁面交付窄 Picker access token，放在記憶體並使用 `Cache-Control: no-store`。禁止把 token 放進 URL、Flask cookie、localStorage 或記錄。OAuth callback 清理回跳網址、設 `Referrer-Policy: no-referrer`，並遮蔽存取及錯誤日誌中的 query、授權碼、state 和憑證。SDK 如需來源資訊，僅在乾淨選檔頁使用適當的 origin 級 Referrer。沿用 HTTPS Google 端點，維持既有 OAuth 安全檢查。

### 課程範圍及來源接合

1. 先以 `teacher_required` 和 `NOTES_COURSE_ACCESS` 核對目前課程。純瀏覽及開啟匯入選單零授權請求。「從 Google 雲端選擇」按需啟動 Picker。貼連結先顯示輸入欄，教師點讀取才檢查本人 Sheets 授權。Picker 設定缺失時，課程管理與已具 Sheets 授權的貼連結入口照常使用。
2. 獨立的匯入流程記錄教師、當前登入世代、原課程、入口類型、期限與修訂。OAuth 用一次性 `state`、`nonce`、PKCE S256，請求開始及選檔／保存 POST 受 CSRF 保護；callback 以 state 與本地登入綁定取代一般表單 CSRF。登出或切換教師應使原 Notes 登入世代失效，必要時和 B 核對 `auth.py` 的最小失效接點，沿用現有登入與登出對使用者的行為。
3. Picker 限單選原生 Google Sheets、無上傳。瀏覽器回傳檔案 ID 與流程識別。後端以 Picker 憑證查 Drive metadata，驗證 ID、MIME type、是否已移入垃圾桶、是否可存取。使用本人 Sheets 憑證讀分頁和格值；貼連結沿用 `source_from_link()` 取得 ID／gid，不請求使用者提供的任意 URL。Google 教師兩入口顯示分頁供單選，合法 gid 可預選後由教師確認。帳密教師保留既有的單分頁及明確 gid 處理。
4. 經 `GoogleSheets.tabs()`、`read()` 與現有 `parse_layout()`，接續命名、題號／題數／小題／全文預覽與 `create_import_preview()`／`save_import()`。解析依表頭、題號、題組、小題標號與合併範圍定位原表的答案錨點。保持 `teacher_id + course_id + spreadsheet_id + gid` 的版本歸組；兩種入口共用同一版本序列。預覽綁定來源、當前流程修訂與教師，網路讀取返回後及發布交易內都重新檢查。改選或取消失效舊預覽，已完成確認的重送回同一版本。上線前由全域 Desktop 憑證產生、尚未確認、無本人授權證明的 Google 教師預覽須重新建立。
5. `process_writeback()` 繼續使用固定版本、相同勝組小題、教師確認、來源重檢與回讀／續填規則。Notes 入口僅按教師類型提供正確的 Sheets client。Google 教師已保存歷史版本亦保留原引用，日後讀寫仍核對本人及原表權限。遇到 Viewer 或受保護目標格時沿用原讀寫錯誤及回讀結果，保持小題標號、非目標內容與合併格式。維持 `list_available_catalogs`、`get_catalog`、`list_course_catalogs`、`get_course_catalog` 及 `EndedSnapshot` 等既有契約。

### 介面及錯誤

Notes Blueprint 管理授權開始、callback、短期 token 交付、檔案選擇及兩入口接合。對內沿用 Flask session、`NOTES_COURSE_ACCESS`、既有 Sheets adapter 和 Quiz provider。對外沿用現有課程講義路由、預覽／保存及回填操作。

| 情境 | 預期回應 |
| --- | --- |
| 未登入或課程無權限 | 沿用登入引導、`TEACHER_REQUIRED` 或 `COURSE_FORBIDDEN`；拒絕跨人、跨課程與失效流程。 |
| Sheets 授權缺少、撤銷或無法刷新 | Google 教師以 `SHEETS_AUTH_REQUIRED` 提示同帳號連接；帳密教師維持 Desktop 提示。 |
| Picker 設定缺失、scope 不符或授權帳號不符 | 顯示可理解的原因及原課程重試／改貼連結，供 Apply 核對專用錯誤碼。沒有窄 token 外送。 |
| 來源不可讀、不可寫或版面不適用 | 沿用 `SHEETS_ACCESS_DENIED`、`NOTES_FORMAT_INVALID` 與既有回填衝突／未驗證回應。 |

## Migration / Rollback

採非破壞的附加 schema 保存個別授權與匯入流程。重跑初始化保留教師、課程、課堂、活動、講義版本與回填紀錄。遷移失敗回滾且可重試，沿用既有資料庫，不自動切換成新 DB。原 Desktop 憑證及 Web 登入設定保留。驗收使用隔離副本核對資料與 ID；若 Picker 需失能，保留兩類教師原有權限、本人 Sheets 路徑及既存資料。

## Risks / Trade-offs

- 同專案的不同 client 仍要由真實 Google 驗證窄 scope、同人核對及 API key／origin 限制。受控測試與 Google 人工驗收分開記錄。取得過廣的 scope 時保留貼連結與重試路徑。
- Google Testing 的 refresh token 可能到期或被撤銷；Google 教師日後回填需要本人仍對原表有寫入權限。舊版本及快照保留，重連時保持教師及活動界線。
- 同瀏覽器多分頁、登出與重連的外部請求可能晚到；以流程與憑證的修訂及所有權重檢處理。此類共用接點須與 B 審查，外部 I/O 不持 SQLite 寫入鎖。
