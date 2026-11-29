# Tasks

## 1. 設定開關

- [x] 1.1 在 `guided_notes/config.py` 的 `load_config()` 加入 `PASSWORD_LOGIN_ENABLED`（`GUIDED_NOTES_PASSWORD_LOGIN` 剛好為 `"1"` 才為真）；驗證：新測試 `test_password_login_toggle.py` 以字典呼叫 `load_config()`，未設定、`"true"`、`"0"`、`""` 皆為 `False`，`"1"` 為 `True`
- [x] 1.2 在 `tests/conftest.py` 的 `app` fixture 於 `create_app` 前加 `monkeypatch.setenv("GUIDED_NOTES_PASSWORD_LOGIN", "1")`；驗證：`.venv\Scripts\python.exe -m pytest` 既有測試全部通過且未修改其他既有測試檔
- [x] 1.3 新增覆寫設定測試：環境變數為 `"1"` 時以 `create_app({"TESTING": True, "PASSWORD_LOGIN_ENABLED": False})` 建立的 app 為關閉狀態；驗證：該測試通過
- [x] 1.4 `.env.example` 新增 `GUIDED_NOTES_PASSWORD_LOGIN=0` 與一行中文註解（說明只有 1 才開啟帳密登入，供本機測試）；驗證：人工檢視檔案只含示範值，`git diff .env.example` 只多兩行

## 2. 登入頁與 POST /login

- [x] 2.1 `guided_notes/auth.py` 的 `login_post()` 在讀表單與查詢資料庫前檢查開關，關閉時回 `render_login("本系統僅提供 Google 登入，請使用 Google 帳號登入。", "PASSWORD_LOGIN_DISABLED", 403)` 且不改 session；驗證：新測試「未設定開關，以正確帳密 POST `/login` → 403、頁面含 `PASSWORD_LOGIN_DISABLED` 與中文訊息、session 無 `teacher_id`，之後 GET `/teacher` 被 302 導向 `/login`」通過
- [x] 2.2 新增測試：關閉時以不存在帳號或錯誤密碼 POST `/login` 與正確帳密的狀態碼及錯誤代碼相同（403、`PASSWORD_LOGIN_DISABLED`）；另以 Google 教師內部帳號提交也得到同樣結果；驗證：測試通過
- [x] 2.3 `render_login()` 傳入 `password_login_enabled` 與 `password_login_hint`（僅關閉且 Google 不可用時為固定提示字串），`login.html` 以條件包住帳密表單並在不可用原因後顯示提示，不新增 template；驗證：`tests/test_ui_styling.py` 仍通過（template 數量 10）
- [x] 2.4 新增測試：未設定開關時 GET `/login` 沒有 `action="/login"` 表單、有「使用 Google 登入」按鈕；開關為 `"1"` 時帳密表單與 Google 按鈕並存，且 HTML 與現行斷言相同；驗證：測試通過
- [x] 2.5 新增測試：未設定開關且 Google 不可用（未設定 client 檔環境變數、檔案不存在、檔案位於 repo 內、網址不支援四種）時，頁面含既有不可用原因與 `GUIDED_NOTES_PASSWORD_LOGIN=1` 提示，且頁面不含 `tmp_path` 路徑、repo 路徑或假 client secret；Google 可用時不顯示提示；驗證：測試通過
- [x] 2.6 新增測試：未設定開關時，以替換 `GOOGLE_LOGIN_TOKEN_EXCHANGE`、`GOOGLE_LOGIN_ID_TOKEN_VERIFIER` 的方式完成 Google 首次登入，導向 `/teacher` 且建立一位教師；Google 取消後的登入頁顯示 `GOOGLE_LOGIN_CANCELLED` 且沒有帳密表單；驗證：測試通過
- [x] 2.7 `guided_notes/google_login.py` 只改 `unavailable_reason()` 中「尚未設定環境變數」那一行：「，請改用帳號密碼登入。」→「，目前無法使用 Google 登入。」，其他地方不動；驗證：`git diff guided_notes/google_login.py` 只有這一行變動，新測試斷言未設定 client 檔時登入頁含「目前無法使用 Google 登入」且不含「請改用帳號密碼登入」，既有 `test_google_login.py` 仍通過
- [x] 2.8 新增測試：關閉時 `flask auth create-teacher` 仍以兩次相同密碼建立帳號並回報完成；驗證：以 `app.test_cli_runner()` 執行的測試通過
- [x] 2.9 `login.html` 刪除多餘的「使用 Google 帳號」標題（使用者要求移除；不影響行為），Google 區塊 `<section>` 改用 `aria-label="Google 登入"` 讓螢幕閱讀器仍能辨識；驗證：新測試斷言開關開啟與關閉時登入頁都沒有該標題且 `<section aria-label="Google 登入">` 存在

## 3. 文件

- [x] 3.1 README「教師 Google 登入」段把「帳號密碼登入仍保留，作為示範模式與備援」改為：預設只提供 Google 登入（與 SpecKit 一致）；本機測試或沒有 Google 設定時可設 `GUIDED_NOTES_PASSWORD_LOGIN=1` 開啟帳號密碼登入；其他內容不刪改；驗證：`git diff README.md` 只改動該句與下一項
- [x] 3.2 README 啟動步驟中 `create-teacher` 段落註明「需先開啟帳密登入（`set "GUIDED_NOTES_PASSWORD_LOGIN=1"`）才能用此帳號登入」；驗證：依 README 指令在新 cmd 視窗執行，設開關後可用該帳號登入

## 4. 整合驗證

- [x] 4.1 執行 `.venv\Scripts\python.exe -m pytest`，全部測試通過；驗證：輸出無失敗，且 `git diff --stat` 確認未改動 `notes*.py`、`results_csv.py`、`db.py`、`activities.py`、`quiz.py` 與 `conftest.py` 以外的既有測試；`google_login.py` 只允許 2.7 的那一行變動
- [x] 4.2 執行 `openspec validate disable-password-login-by-default --strict`；驗證：無錯誤
- [x] 4.3 人工驗收（AI 不得代勾）：不設 `GUIDED_NOTES_PASSWORD_LOGIN`、設定 `GUIDED_NOTES_GOOGLE_WEB_CLIENT_SECRETS` 後啟動，以 `http://127.0.0.1:5000/login` 開啟，確認只有「使用 Google 登入」按鈕、沒有帳密表單，以 Google 帳號登入成功進入教師首頁
- [x] 4.4 人工驗收（AI 不得代勾）：在同一 cmd 設 `set "GUIDED_NOTES_PASSWORD_LOGIN=1"` 後重新啟動，確認登入頁出現帳密表單與 Google 按鈕並存，並以 `create-teacher` 建立的帳號成功登入

### 人工驗收結果（2026-11-29，由組員執行）

- 4.3 ✅ 未設定 `GUIDED_NOTES_PASSWORD_LOGIN`、已設定 Google Web OAuth：登入頁只有「使用 Google 登入」按鈕，沒有帳密表單與開關提示；以 Google 帳號登入成功進入教師首頁。
- 4.4 ✅ 設 `GUIDED_NOTES_PASSWORD_LOGIN=1` 重新啟動：帳密表單與 Google 按鈕並存，以 `create-teacher` 建立的 teacher1 登入成功。
- 另外確認 ✅ 關閉開關且未設定 Google：Google 按鈕停用，顯示原因與 `GUIDED_NOTES_PASSWORD_LOGIN=1` 提示，沒有帳密表單，也沒有檔案路徑。

## Workflow follow-up

- verify：執行 openspec verify，確認實作與規劃一致。
- sync：同步 delta specs 到主規格；同時手動將 `openspec/specs/teacher-google-login/spec.md` 的 Purpose 改為 design.md「Spec 同步說明（Purpose）」的文字。sync 後應為 `app-foundation` 11 個 Requirement／31 個 Scenario、`teacher-google-login` 17 個 Requirement／43 個 Scenario。
- archive：封存本 change。
- commit：由組員自行 commit（AI 不 commit、不 push）。
- 發 PR。
- 另一位組員審查。
- 審查通過後合併。
