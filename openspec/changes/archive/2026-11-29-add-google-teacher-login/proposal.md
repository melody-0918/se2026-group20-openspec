# Proposal

## Why

目前教師只能以命令列建立的帳號密碼登入。SpecKit 組已提供教師 Google 登入（SpecKit 007），兩組使用者功能須一致，因此本組新增 Google 登入。教師可直接用 Google 帳號進入自己的課程管理，帳密登入則保留，作為示範模式與備援。

## What Changes

- 教師登入頁新增「使用 Google 登入」按鈕，走 OAuth 授權碼流程（PKCE S256），scope 只有 `openid`、`email`、`profile`。（本組自行決定，對應 SpecKit 007）
- 教師身分以驗證後 ID token 的 `sub` 搭配正規化的 `iss` 識別。不以 email 或顯示名稱判斷，也不依 email 自動合併帳號。第一次登入建立新教師，再次登入回到同一位教師；並行的首次登入不得重複建立教師。（本組自行決定，對應 SpecKit 007）
- 登入流程驗證 `state` 與 `nonce`，兩者只能使用一次；`state`、`nonce` 與 PKCE verifier 存在伺服器端的登入嘗試紀錄。嘗試紀錄被消耗後（成功、取消、失敗或重放），清除 nonce 與 code_verifier 欄位；開始新的登入時，以一條 DELETE 刪除已過期的嘗試紀錄。（本組自行決定）
- 取消、失敗、過期、竄改或重放時，不建立教師也不登入，登入頁以既有的「錯誤代碼＋中文說明」格式提示重試。（本組自行決定，對應 SpecKit 007）
- 重新導向 URI 依教師目前使用的網址選擇，只接受 `http://127.0.0.1:5000/auth/google/callback` 與 `http://localhost:5000/auth/google/callback`；不全域關閉 oauthlib 的 HTTPS 檢查。（本組自行決定）
- OAuth Web application client 檔的路徑由環境變數 `GUIDED_NOTES_GOOGLE_WEB_CLIENT_SECRETS` 指定，檔案須在 repo 外，內容不得輸出到日誌或畫面。未設定或檔案不存在時，Google 按鈕停用並說明原因，帳密登入照常可用。（本組自行決定）
- Google 教師無法以帳號密碼登入；帳密教師與 Google 教師並存，資料互相隔離，沿用既有的教師權限檢查。（本組自行決定）
- 教師首頁顯示目前登入身分（Google 教師顯示 email，帳密教師顯示帳號）。登出只撤銷本系統的教師身分，不影響學生加入證明 cookie，也不宣稱已登出 Google。（本組自行決定，對應 SpecKit 007）
- 登入成功時先清除 session，再寫入教師身分。（本組自行決定）
- 自動測試以可替換的 token 交換與 ID token 驗證函式模擬 Google，不連網。（本組自行決定）

## Out of Scope

- Google Picker（雲端選檔）；修改 notes 的 Google Sheets 授權機制（登入 Google 不等於取得 Sheets 權限）。
- 把既有帳密教師綁定到 Google 帳號、刪除帳密登入、修改首頁（首頁已有教師與學生兩個入口）。
- 學生使用 Google 帳號：學生仍以加入碼與組名加入。
- 修改在線狀態、quiz、notes 的程式與資料表；`align-classroom-rules`（已暫停）。
- 限制可登入的 Google 網域或帳號名單。
- 新增套件：只使用 `pyproject.toml` 已有的 google-auth、google-auth-oauthlib、requests 等。
- 撤銷 Google 端的授權或登出 Google。

## Capabilities

### New Capabilities

- `teacher-google-login`：教師以 Google 帳號登入及登出，包含授權流程安全、Google 身分與教師的對應、與帳密登入並存，以及登入身分顯示。

### Modified Capabilities

無。既有 `app-foundation`、`activities`、`quiz`、`guided-notes` 主規格的需求不變。

## Impact

- `guided_notes/auth.py`：新增 Google 登入開始與 callback 路由；帳密登入排除 Google 教師；`create-teacher` 拒絕保留的 `google:` 帳號前綴。
- 新增 Google 登入模組（例如 `guided_notes/google_login.py`）：在請求時讀取選填的 `GUIDED_NOTES_GOOGLE_WEB_CLIENT_SECRETS`、組授權網址、交換 token、驗證 ID token，並提供可在測試中替換的函式。
- `guided_notes/config.py`：不修改；`load_config` 的必要環境變數維持不變。
- `guided_notes/db.py`：新增 `teacher_google_identities` 與 `google_login_attempts` 資料表；既有資料庫重新執行 `init-db` 即可安全建立，`teachers` 表不變。
- `guided_notes/templates/login.html`、`teacher.html`：新增 Google 按鈕與停用說明、顯示登入身分。
- `guided_notes/pages.py`：教師首頁查詢並傳入登入身分。
- `.env.example`、`README.md`：說明新的環境變數（只放虛構路徑）、Google Cloud 設定的兩個重新導向 URI，以及人工驗收步驟。
- `tests/`：新增 Google 登入測試，不連網、不需要真實憑證。
- 依賴套件：無新增。
