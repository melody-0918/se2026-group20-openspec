# Tasks

## 1. 資料表與設定

- [x] 1.1 在 `db.py` 的 SCHEMA 新增 `teacher_google_identities`（`UNIQUE(issuer, subject)`、`teacher_id UNIQUE`）與 `google_login_attempts`（`state_hash UNIQUE`、可清空的 `nonce` 與 `code_verifier`、`expires_at`、`consumed_at`），不修改 `teachers`。驗證：以 pytest 在含既有教師、課程、課堂、proof、作答資料的資料庫連續執行兩次 `init_db()`，確認新表存在、既有資料不變。
- [x] 1.2 新增 Google 登入設定讀取：選填的 `GUIDED_NOTES_GOOGLE_WEB_CLIENT_SECRETS`；可用條件為已設定、檔案存在、實際路徑在專案根目錄外、目前 host 在白名單；只在開始登入或 callback 時讀檔，並要求 `web` 區段。驗證：pytest 涵蓋未設定、檔案不存在、檔案位於 repo 內、`installed` 類型、host 不在白名單各情況，結果都是不可用；並斷言判定可用性時不開啟檔案、錯誤訊息不含檔案內容。
- [x] 1.3 更新 `.env.example`（只放虛構路徑）與 `README.md`：新環境變數、Google Cloud Web application client 須登記的兩個重新導向 URI、需重新執行 `init-db`、Google 登入不等於 Sheets 授權。驗證：檢查文件只有虛構值，並依 README 指令在空白資料庫執行 `init-db` 成功。

## 2. 授權開始與登入嘗試

- [x] 2.1 實作 `POST /auth/google/start`：需 CSRF；依 `request.host` 選擇重新導向 URI；以一條 DELETE 刪除過期嘗試後 INSERT 新嘗試；session 只存 attempt id；用 Flow 產生授權網址（`openid email profile`、`state`、`nonce`、PKCE S256、`prompt=select_account`、`access_type=online`）。驗證：pytest 以 `base_url` 分別為 `http://localhost:5000` 與 `http://127.0.0.1:5000` 送出請求，斷言 302 的網址包含 `code_challenge`、`code_challenge_method=S256`、`nonce`、`prompt=select_account`、對應的 `redirect_uri`，且 scope 只有三項；缺少 CSRF 時回 400 且不新增嘗試。
- [x] 2.2 實作嘗試清理與可替換時鐘 `GOOGLE_LOGIN_NOW`。驗證：pytest 替換時鐘建立已過期與未過期的嘗試，開始新登入後確認只有過期紀錄被刪除，且清理只執行一條 DELETE。
- [x] 2.3 Google 登入不可用時直接送出開始請求，回到登入頁並顯示 `GOOGLE_LOGIN_UNAVAILABLE`。驗證：pytest 確認回應為登入頁、狀態碼 503、含錯誤代碼與中文說明，不導向 Google，也不新增嘗試。

## 3. callback、token 交換與 ID token 驗證

- [x] 3.1 實作 callback 的消耗判定：先讀取 session 中的 attempt id，只有與登入嘗試的 id 相符時才從 session 移除（不符時保留原值）；在 `BEGIN IMMEDIATE` 內以 `state_hash` 找到嘗試後，一律標記已使用並清除 nonce 與 verifier；依序判定缺少或不符的 state、重放、session 不符、過期、`error=access_denied`、缺少 code。驗證：pytest 逐一涵蓋上述情況，確認對應的 `GOOGLE_LOGIN_FAILED`／`GOOGLE_LOGIN_EXPIRED`／`GOOGLE_LOGIN_CANCELLED`、教師數量不變、未登入，且被對應到的嘗試其 nonce 與 code_verifier 為 NULL。
- [x] 3.2 實作正式的 token 交換（以 `requests` POST 到 `token_uri`，逾時 10 秒，只接受 https），並可由 `GOOGLE_LOGIN_TOKEN_EXCHANGE` 替換。驗證：pytest 以假的交換函式斷言收到的表單含 `code`、`code_verifier`、與開始時相同的 `redirect_uri` 及 `grant_type=authorization_code`；以 monkeypatch 替換 `requests.post` 測試非 https 的 `token_uri` 被拒、非 200 或缺少 `id_token` 回 `GOOGLE_LOGIN_FAILED`；全程不連網。
- [x] 3.3 實作正式的 ID token 驗證（`verify_oauth2_token`，帶 `audience=client_id`），另外比對 nonce 與 `sub`，並正規化 iss；可由 `GOOGLE_LOGIN_ID_TOKEN_VERIFIER` 替換。驗證：pytest 以 monkeypatch 替換 `google.oauth2.id_token.verify_oauth2_token`，斷言呼叫時帶正確的 audience；驗證函式拋錯、nonce 不符、缺少 `sub` 時都回 `GOOGLE_LOGIN_FAILED`；兩種 iss 寫法正規化為同一值。
- [x] 3.4 確保不輸出機敏內容、不全域放寬：日誌只記錄例外類別或 HTTP 狀態。驗證：pytest 用含可辨識假 secret 的 client 檔與假授權碼跑完失敗流程，以 `caplog` 與回應內容確認不含假 secret、授權碼或 token；並在成功與失敗流程後斷言 `os.environ` 沒有 `OAUTHLIB_INSECURE_TRANSPORT` 與 `OAUTHLIB_RELAX_TOKEN_SCOPE`。

## 4. 身分對應與帳密並存

- [x] 4.1 在 `BEGIN IMMEDIATE` 內以 `(issuer, subject)` 查詢或建立教師（`username=google:<uuid>`、`password_hash=!google-login-only`），每次登入更新 email；遇到 `IntegrityError` 時 rollback 並重新查詢。驗證：pytest 確認首次登入建立一位教師且課程列表為空；同 sub 不同 email 回到同一教師；同 email 不同 sub 為兩位教師；以兩條資料庫連線模擬並行首次登入，結果只有一位教師與一筆身分對應。
- [x] 4.2 登入成功時先 `session.clear()`，再寫入 `teacher_id` 並導向 `/teacher`。驗證：pytest 先以帳密教師登入，再完成 Google 登入，確認 session 只剩 Google 教師身分，舊的 attempt id 也已移除。
- [x] 4.3 帳密登入排除 Google 教師，`create-teacher` 拒絕 `google:` 前綴（先去除前後空白，不分大小寫）。驗證：pytest 以 Google 教師的內部帳號加任意密碼登入時得到 `LOGIN_FAILED` 401；帳密教師仍能登入；CLI runner 以 `google:x`、` Google:y` 建立時失敗且不新增資料。
- [x] 4.4 驗證權限隔離沿用既有檢查。驗證：pytest 讓兩位 Google 教師，以及一位 Google 教師與一位帳密教師各自建立課程與課堂，確認課程列表只顯示自己的課程，開啟對方的課程或課堂網址時被拒絕且不洩漏內容。

## 5. 頁面與登出

- [x] 5.1 `login.html` 新增「使用 Google 登入」的 CSRF 表單；不可用時停用並以中文說明原因，錯誤沿用 `<strong>錯誤代碼</strong> 說明` 格式並附重試提示，按鈕套用既有共用樣式。驗證：pytest 以 test client 檢查可用、未設定、host 不允許三種狀態的 HTML，以及取消後頁面顯示 `GOOGLE_LOGIN_CANCELLED` 與重試提示；`tests/test_ui_styling.py` 的共用樣式檢查維持通過。
- [x] 5.2 教師首頁顯示目前身分（Google 教師顯示 email 或「Google 教師」，帳密教師顯示帳號）與登出按鈕。驗證：pytest 分別以兩種教師登入，檢查首頁文字。
- [x] 5.3 確認登出不影響學生加入證明，且不宣稱已登出 Google。驗證：pytest 在同一 client 先以學生加入課堂，再讓教師登入及登出，確認 `guided_notes_join_proof` cookie 仍在、學生狀態 API 仍回傳原組別，且登出後的頁面不含「登出 Google」等字樣。

## 6. 整合與人工驗收

- [x] 6.1 執行全部自動測試：`.venv\Scripts\python.exe -m pytest`。驗證：輸出全數通過，包含新的 Google 登入測試及既有 foundation、activities、quiz、notes、presence、CSV、UI 回歸測試。
- [x] 6.2 執行 `openspec validate add-google-teacher-login`。驗證：輸出顯示 change 有效。
- [x] 6.3 人工驗收：未設定 `GUIDED_NOTES_GOOGLE_WEB_CLIENT_SECRETS` 時啟動，記錄登入頁 Google 按鈕停用及說明文字，且帳密教師登入成功。
- [x] 6.4 人工驗收：設定 repo 外的 client 檔後，以 Google 測試帳號首次登入，記錄建立新教師且課程列表為空；建立一門課程後登出再登入，記錄回到同一位教師、課程仍在，首頁顯示該帳號的 email。
- [x] 6.5 人工驗收：在 Google 授權頁按取消，記錄回到登入頁並顯示 `GOOGLE_LOGIN_CANCELLED` 與重試提示，且未建立教師；再按一次「使用 Google 登入」可正常完成。
- [x] 6.6 人工驗收：Google 教師與帳密教師各自建立課程與課堂，記錄雙方課程列表互相看不到，且以對方課堂網址直接開啟時被拒絕。（兩個不同 Google 帳號的隔離由 4.4 的自動測試涵蓋）
- [x] 6.7 人工驗收：以該 Google 測試帳號的 email 當帳號、任意密碼嘗試帳密登入，記錄顯示 `LOGIN_FAILED`。（以內部帳號 `google:<uuid>` 登入的情況由自動測試 4.3 涵蓋）
- [x] 6.8 人工驗收：同一瀏覽器先以學生加入課堂，接著教師登入後登出，記錄學生頁重新整理後仍顯示原課堂與組別。
- [x] 6.9 人工驗收：分別以 `http://127.0.0.1:5000` 與 `http://localhost:5000` 開啟並完成 Google 登入，記錄兩種網址都登入成功並回到同一位教師。
