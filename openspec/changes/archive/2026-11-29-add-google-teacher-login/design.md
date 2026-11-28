# Design

## Context

動機與範圍見 [proposal.md](proposal.md)，對外行為見 [specs/teacher-google-login/spec.md](specs/teacher-google-login/spec.md)。

現況：
- `guided_notes/auth.py` 以 `teachers(username, password_hash)` 驗證帳密。登入成功後執行 `session.clear()`，再寫入 `session["teacher_id"]`；登出也執行 `session.clear()`。`teachers` 的兩個欄位都是 `NOT NULL`，而 `courses`、`notes_versions` 等多張表以外鍵參照 `teachers(id)`。
- 所有教師權限檢查都以 `session["teacher_id"]` 為準（`pages.teacher_required`、activities、notes），Google 教師只要取得相同的 `teacher_id` 即可沿用既有權限。
- Flask session 是有簽章、未加密的 cookie（`SameSite=Lax`、`HttpOnly`）。狀態變更請求由 `security.validate_request_token` 檢查 CSRF。
- 學生加入證明存在獨立的 `guided_notes_join_proof` cookie，不在 Flask session 中，所以 `session.clear()` 不會影響學生。
- notes 以 `InstalledAppFlow` 和 `NOTES_GOOGLE_*` 環境變數處理 Sheets 授權，本 change 不碰這部分。
- 已安裝版本：google-auth 2.63.1、google-auth-oauthlib 1.5.0、oauthlib 4.0.1、requests-oauthlib 2.0.0、requests 2.34.2；不新增套件。

## Goals / Non-Goals

**Goals:**
- 用既有套件完成授權碼流程、PKCE S256，以及完整的 ID token 驗證（簽章、`iss`、`aud`、`exp`、`nonce`）。
- `state`、`nonce`、verifier 只能用一次，並由伺服器端保存，不依賴客戶端 cookie 的內容。
- Google 教師與帳密教師共用 `teachers.id` 及既有權限檢查，且無法互相冒用。
- 不全域放寬 oauthlib 的安全檢查：程式不設定 `OAUTHLIB_INSECURE_TRANSPORT`，也不設定 `OAUTHLIB_RELAX_TOKEN_SCOPE`。

**Non-Goals:**
- refresh token、離線存取、呼叫 Google API 取得其他資料。
- 背景清理執行緒或排程。
- 讓 Google 登入與 notes 的 Sheets token 共用。

## Decisions

### D1 授權網址與 PKCE：使用 `google_auth_oauthlib.flow.Flow`

- `POST /auth/google/start` 是帶 CSRF 的表單，避免第三方用連結觸發登入。伺服器以 `Flow.from_client_config(config, scopes=["openid", "email", "profile"], redirect_uri=...)` 建立 Flow，並呼叫 `authorization_url(state=..., nonce=..., prompt="select_account", access_type="online")`。
- Flow 會自動產生 PKCE verifier，並加上 `code_challenge` 與 `code_challenge_method=S256`。產生後讀出 `flow.code_verifier`，存進登入嘗試紀錄。
- `state` 與 `nonce` 由 `secrets.token_urlsafe(32)` 產生。
- 替代方案：自行組授權網址並計算 challenge。可行但重複既有套件的功能，因此不採用。

### D2 換 token：以 `requests` 直接 POST 到 client 設定的 `token_uri`

- callback 以 `code`、`client_id`、`client_secret`、`redirect_uri`、`grant_type=authorization_code`、`code_verifier` 送出表單，逾時 10 秒，只接受 `https://` 的 `token_uri`。
- 不用 `Flow.fetch_token`，因為 Google 會把 `email`、`profile` 回傳成 `https://www.googleapis.com/auth/userinfo.*`。oauthlib 4.0.1 在 scope 字串改變時會拋出 `Warning`，唯一的關閉方式是全域環境變數 `OAUTHLIB_RELAX_TOKEN_SCOPE`，而這違反「不全域放寬」的目標。
- 因為 callback 自己取出 `code`，不交給 oauthlib 解析 `authorization_response`，所以 `http://` 的 loopback callback 不會觸發 `InsecureTransportError`。本機放寬只靠「重新導向 URI 白名單」完成（D5），不需要 `OAUTHLIB_INSECURE_TRANSPORT`。
- 換 token 失敗（網路、非 200、缺少 `id_token`）一律視為 `GOOGLE_LOGIN_FAILED`，記錄日誌時只寫例外類別或 HTTP 狀態，不寫回應內容或 client secret。

### D3 ID token 驗證

- 使用 `google.oauth2.id_token.verify_oauth2_token(id_token, google.auth.transport.requests.Request(), audience=client_id, clock_skew_in_seconds=10)`，涵蓋簽章（Google 公鑰）、`aud`、`exp`/`iat`，以及 `iss` 必須是 `accounts.google.com` 或 `https://accounts.google.com`。
- 這個函式不檢查 nonce，所以程式另外以 `hmac.compare_digest` 比對 claims 的 `nonce` 與嘗試紀錄中的 nonce。`sub` 缺少或為空也視為失敗。
- `iss` 正規化成 `https://accounts.google.com` 後才存，避免同一個 `sub` 因 iss 寫法不同而建出兩位教師。
- `email` 只用於顯示；不使用 `email_verified`、`hd` 做身分判斷。

### D4 可替換的對外函式（測試不連網）

- 照 `NOTES_ENDED_SNAPSHOT` 的模式，從 `app.config` 取得 `GOOGLE_LOGIN_TOKEN_EXCHANGE(token_uri, form) -> dict` 與 `GOOGLE_LOGIN_ID_TOKEN_VERIFIER(id_token, client_id) -> claims`。未設定時使用 D2、D3 的正式實作。
- 現在時間由可替換的 `GOOGLE_LOGIN_NOW` 提供（預設為系統時間），測試以它推進時間驗證過期，不使用 sleep。
- 另以 monkeypatch 替換 `google.oauth2.id_token.verify_oauth2_token`，測試正式 verifier 會帶 `audience=client_id`，並在 nonce 不符、`sub` 缺少或 iss 寫法不同時得到正確結果。

### D5 重新導向 URI 依目前網址選擇

- 白名單：`127.0.0.1:5000 -> http://127.0.0.1:5000/auth/google/callback`、`localhost:5000 -> http://localhost:5000/auth/google/callback`。
- 開始登入時以 `request.host` 查白名單，查到的 URI 存進嘗試紀錄，換 token 時使用同一個值。
- 兩個 host 的 session cookie 互不相通，因此從哪個網址開始，就回到哪個網址。
- 不在白名單的 host：登入頁停用 Google 按鈕，說明請改用上述兩個網址之一；直接 POST 開始路由則回 `GOOGLE_LOGIN_UNAVAILABLE`。

### D6 登入嘗試紀錄：伺服器端 `google_login_attempts`

```
google_login_attempts(
  id TEXT PRIMARY KEY,               -- 隨機識別，存在 session["google_login_attempt"]
  state_hash TEXT NOT NULL UNIQUE,   -- sha256(state)
  nonce TEXT,                        -- 消耗後清為 NULL
  code_verifier TEXT,                -- 消耗後清為 NULL
  redirect_uri TEXT NOT NULL,
  created_at REAL NOT NULL, expires_at REAL NOT NULL,  -- 有效 10 分鐘
  consumed_at REAL)
```

- **開始登入**：先執行一條 `DELETE FROM google_login_attempts WHERE expires_at <= ?` 刪除過期紀錄，再 INSERT 新紀錄，並把 `id` 寫進 session。不新增背景執行緒。
- **callback 消耗**：先讀取 session 中的 attempt id（暫不移除）。接著在 `BEGIN IMMEDIATE` 內以 `state_hash` 查詢；只要查到，就一律 `UPDATE ... SET consumed_at=?, nonce=NULL, code_verifier=NULL`，所以成功、取消、失敗、過期、重放都會清除這兩個欄位。COMMIT 後才在交易外進行網路請求，不在持有寫鎖時連網。判定順序如下：
  1. 沒有 `state`，或找不到 `state_hash` → `GOOGLE_LOGIN_FAILED`。
  2. `consumed_at` 已有值 → 重放，`GOOGLE_LOGIN_FAILED`。
  3. 紀錄 `id` 與 session 中的 attempt id 不符（含 session 沒有 attempt id）→ `GOOGLE_LOGIN_FAILED`，可擋下 login CSRF。此時保留 session 中原本的 attempt id，所以同一瀏覽器較早開始的那次 callback 失敗時，不會破壞最後開始的那次。只有紀錄 `id` 與 session 中的 attempt id 相符時（含之後判定為過期、取消或失敗），才從 session 移除 attempt id。
  4. `expires_at <= now` → `GOOGLE_LOGIN_EXPIRED`。
  5. Google 回傳 `error`（`access_denied` 等）→ `GOOGLE_LOGIN_CANCELLED`。
  6. 缺少 `code` → `GOOGLE_LOGIN_FAILED`。
  7. 進行換 token 與驗證（D2、D3）。
- 已消耗但尚未過期的紀錄保留到過期，以便辨識重放；過期後由下一次開始登入刪除，屆時重放會落到第 1 條。
- 替代方案：存在 Flask session 中。session 只有簽章、沒有加密，verifier 會暴露在 cookie，舊 cookie 也能重送，伺服器無法讓它失效，因此不採用。

### D7 身分對應：新增 `teacher_google_identities`，`teachers` 不變

```
teacher_google_identities(
  teacher_id INTEGER NOT NULL UNIQUE REFERENCES teachers(id),
  issuer TEXT NOT NULL, subject TEXT NOT NULL,
  email TEXT,                         -- 只用於顯示，每次登入更新
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (issuer, subject))
```

- Google 教師的 `teachers.username` 為 `google:<uuid4 hex>`，`password_hash` 為固定值 `!google-login-only`。這不是合法的 werkzeug 雜湊格式，`check_password_hash` 一律回傳 `False`。
- 防止 Google 教師用帳密登入，共三層：
  1. 上述固定雜湊值。
  2. 帳密登入的查詢加上 `NOT EXISTS (SELECT 1 FROM teacher_google_identities WHERE teacher_id = teachers.id)`。
  3. `create-teacher` 拒絕以 `google:` 開頭的帳號（比對時不分大小寫，並先去除前後空白）。
- 替代方案：讓 `teachers` 的欄位允許 NULL，或新增 `auth_type` 欄位。SQLite 要放寬 `NOT NULL` 必須重建整張表，而多張表以外鍵參照它，風險高、收益低，因此不採用。

### D8 並行首次登入

- 在 `BEGIN IMMEDIATE` 內先以 `(issuer, subject)` 查詢：查到就更新 email 並回傳 `teacher_id`；查不到就 INSERT `teachers`，再 INSERT identity，然後 COMMIT。
- `BEGIN IMMEDIATE` 讓兩個寫入依序執行，第二個請求會看到第一個已建立的紀錄。`UNIQUE(issuer, subject)` 是最後防線：遇到 `IntegrityError` 就 rollback 並重新查詢，取用已存在的教師。

### D9 登入成功、登出與身分顯示

- 登入成功時：`session.clear()`，再寫入 `session["teacher_id"]`，導向 `/teacher`。學生 proof cookie 不在 session 中，不受影響。
- 登出維持既有的 `session.clear()` 與導回首頁，頁面文字不提 Google。
- 教師首頁顯示目前身分：有 Google identity 就顯示「Google 教師：<email>」（沒有 email 時顯示「Google 教師」），否則顯示「帳號：<username>」。

### D10 設定與機敏資料

- 環境變數 `GUIDED_NOTES_GOOGLE_WEB_CLIENT_SECRETS` 是選填的 repo 外檔案路徑，在請求時讀取，不寫進 `load_config` 的必要變數，未設定也不影響啟動。
- 「可用」的判定：變數已設定、檔案存在、檔案實際路徑不在專案根目錄之內，且目前 host 在白名單（D5）。登入頁渲染時只檢查以上條件，不讀檔案內容。
- 開始登入或 callback 時才讀檔：JSON 須含 `web` 區段（Web application 類型），否則為 `GOOGLE_LOGIN_UNAVAILABLE`。client 內容、client secret、code、token 都不寫進日誌、錯誤訊息或頁面。
- `.env.example` 只放虛構路徑（例如 `C:\private\google-web-client.json`）。
- 其他機敏設定沿用既有做法：教師密碼以不回顯提示輸入並雜湊儲存；secret key 來自 `GUIDED_NOTES_SECRET_KEY`。資料庫在 `instance/`，且 `*.sqlite3` 已列入 `.gitignore`，登入嘗試紀錄不會進 repo。

### D11 介面與錯誤代碼

| 路由 | 輸入 | 成功輸出 | 錯誤 |
|---|---|---|---|
| `GET /login` | 無 | 登入頁；Google 按鈕可用，或停用並附原因 | 無 |
| `POST /auth/google/start` | `csrf_token` | 302 導向 Google 授權網址 | CSRF 無效：400（既有 JSON）；`GOOGLE_LOGIN_UNAVAILABLE` 503（登入頁） |
| `GET /auth/google/callback` | `state`、`code` 或 `error` | 302 導向 `/teacher` | `GOOGLE_LOGIN_CANCELLED` 400、`GOOGLE_LOGIN_EXPIRED` 400、`GOOGLE_LOGIN_FAILED` 400（登入頁） |
| `POST /login` | 帳號、密碼 | 既有行為 | Google 教師：沿用 `LOGIN_FAILED` 401 |

- 錯誤都在登入頁以既有的 `<strong>錯誤代碼</strong> 中文說明` 顯示，並附「請重新按『使用 Google 登入』」的重試提示。
- 錯誤訊息不區分「教師不存在」或其他細節，也不包含 token 或 Google 回應內容。
- 本 change 不改變 activities、quiz、notes 的介面，它們仍只依 `session["teacher_id"]` 判斷教師。

## Risks / Trade-offs

- [正式驗證需要連網取得 Google 公鑰] → 只影響實際 Google 登入；自動測試以 D4 的函式替換，人工驗收在有網路的本機進行。
- [自行 POST 換 token，而不是用 `Flow.fetch_token`] → 範圍小、行為明確；以測試斷言送出的表單欄位（含 `code_verifier` 與相同的 `redirect_uri`），並只接受 https 的 `token_uri`。
- [`email` 可能改變或缺少] → 只用於顯示，每次登入更新；身分不受影響。
- [任何 Google 帳號都能在本機建立教師] → 系統只在本機執行，屬於刻意接受的範圍；網域限制列為 Out of Scope。
- [同一瀏覽器的教師 session 會讓學生加入頁轉到課程列表（既有行為）] → 人工驗收時先讓教師登出，再看學生頁；本 change 不修改該行為。
- [已消耗的紀錄要到過期才刪除] → 最多保留 10 分鐘；不含 nonce 與 verifier，只剩 state 雜湊。

## Migration Plan

1. 既有資料庫重新執行 `flask --app guided_notes init-db`。兩張新表以 `CREATE TABLE IF NOT EXISTS` 建立，既有資料不變。
2. 在 Google Cloud 建立 Web application OAuth client，加入兩個重新導向 URI，把 JSON 放到 repo 外，設定 `GUIDED_NOTES_GOOGLE_WEB_CLIENT_SECRETS`。
3. 回退：取消設定環境變數，Google 按鈕即停用，帳密登入不受影響；新增的表可以保留。

## Open Questions

無。環境變數名稱 `GUIDED_NOTES_GOOGLE_WEB_CLIENT_SECRETS` 屬於本組程式內部設定，不影響兩組使用者功能一致，已定案。
