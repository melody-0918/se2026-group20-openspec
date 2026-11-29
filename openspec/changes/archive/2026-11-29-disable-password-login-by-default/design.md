# Design

## Context

動機見 proposal.md 的 Why。現況：

- `guided_notes/config.py` 的 `load_config()` 讀 `GUIDED_NOTES_SECRET_KEY`、`GUIDED_NOTES_DATABASE`、`GUIDED_NOTES_DEMO_CATALOG`（`== "1"` 判斷），`create_app(test_config)` 先套 `load_config()` 再套覆寫設定。
- `guided_notes/auth.py` 的 `render_login()` 是登入頁唯一的渲染入口：GET `/login`、POST `/login` 失敗、Google start/callback 失敗都經由它；它向 `google_login.unavailable_reason(request.host)` 取得 Google 不可用原因。
- `login.html` 固定輸出帳密表單與 Google 區塊；CSRF token 由兩個表單各自帶出，既有測試從頁面抓第一個 `csrf_token`。
- CSRF 驗證是 `create_app` 註冊的全域 `before_request`（呼叫 `security.validate_request_token()`），在進入 view 前就拒絕無效請求。
- `google_login.py` 的「未設定環境變數」原因文字為「尚未設定環境變數 GUIDED_NOTES_GOOGLE_WEB_CLIENT_SECRETS，請改用帳號密碼登入。」，在帳密登入關閉時會誤導；本次例外只允許修改這一行字串（見 D5）。
- `tests/test_ui_styling.py` 斷言 templates 目錄恰有 10 個 HTML 檔，因此不能新增 template。

## Goals / Non-Goals

**Goals:**
- 開關在單一地方解析成布林設定 `PASSWORD_LOGIN_ENABLED`，所有登入頁與 POST `/login` 行為只依此值分支。
- 開啟時的 HTML 輸出與目前逐字相同，既有測試不需修改。

**Non-Goals:**
- 不改 Google 登入流程或任何 Google 相關錯誤代碼；`google_login.py` 除 D5 的一行字串外不動。
- 不改 CSRF、session、教師頁存取保護的機制。

## Decisions

### D1. 設定讀取：`PASSWORD_LOGIN_ENABLED = values.get("GUIDED_NOTES_PASSWORD_LOGIN") == "1"`
沿用 `DEMO_CATALOG` 的嚴格比對寫法，不做 `strip()`、不接受 `true`/`yes`，讓「只有剛好 `1` 才開啟」可被測試精確驗證。`create_app` 既有的 `app.config.update(test_config)` 已讓覆寫設定優先，不需另寫邏輯。
- 替代方案：接受 `true`/`yes`/`on` → 與使用者規則衝突，且讓預設關閉的安全性依賴字串解析，不採用。

### D2. POST `/login` 關閉時回 403 並重新渲染登入頁（不採 404）
關閉時 `login_post()` 第一行即檢查 `current_app.config["PASSWORD_LOGIN_ENABLED"]`，為假就 `return render_login("本系統僅提供 Google 登入，請使用 Google 帳號登入。", "PASSWORD_LOGIN_DISABLED", 403)`，在讀取表單欄位與查詢資料庫之前返回，也不碰 `session`。
- 選 403 的理由：路由確實存在、請求格式也正確，是「伺服器理解但依設定拒絕」，語意就是 403 Forbidden；回登入頁並帶錯誤代碼與中文訊息，符合「共用錯誤回應格式」需求，舊分頁或書籤送出表單的老師能直接看到 Google 按鈕繼續操作。
- 不選 404：會讓使用者看到通用錯誤頁、失去返回登入的上下文，且與 GET `/login` 存在相矛盾；隱藏端點對本機作業沒有實際安全效益（回應與帳密內容無關，本來就不洩漏帳號）。
- 不選 405：同一 URL 的 GET 存在，405 表示方法不支援，語意上是「永久不提供」，但此功能可由開關開啟，且 Flask 的 405 不會帶中文訊息。
- CSRF 仍先於此檢查：缺少或無效 CSRF token 的 POST 維持既有 CSRF 拒絕，不會走到 403 分支。

### D3. 登入頁渲染：`render_login()` 多傳兩個模板變數
`render_login()` 新增傳入 `password_login_enabled` 與 `password_login_hint`（僅在「關閉且 Google 不可用」時為固定中文字串「本機測試可設定環境變數 GUIDED_NOTES_PASSWORD_LOGIN=1 後重新啟動，以開啟帳號密碼登入。」，否則為 `None`）。`login.html` 以 `{% if password_login_enabled %}` 包住既有帳密 `<form>`，Google 區塊移除多餘標題，以 aria-label="Google 登入" 標示（task 2.9），提示放在不可用原因之後。
- 提示是固定字串，只含開關名稱與值，不組合任何路徑、環境變數值或檔案內容。
- 因為所有登入頁都經過 `render_login()`，Google 失敗／取消後的頁面自動同樣隱藏帳密表單。
- 開啟時兩個條件區塊都輸出與目前相同的 HTML，既有字串斷言（如 `'action="/login"' in body`）不受影響。
- 替代方案：另建 `login_google_only.html` → 會讓 template 數量變 11，破壞 `test_ui_styling.py` 的既有斷言，不採用。

### D4. 測試策略
- `tests/conftest.py` 的 `app` fixture 加 `monkeypatch.setenv("GUIDED_NOTES_PASSWORD_LOGIN", "1")`（放在 `create_app` 之前）→ 所有既有測試在開啟狀態下執行，不需修改。
- 新檔 `tests/test_password_login_toggle.py` 覆蓋關閉狀態：
  - 設定值：直接呼叫 `load_config()`，以字典傳入未設定／`"true"`／`"0"`／`""`／`"1"`；另以 `create_app({"TESTING": True, "PASSWORD_LOGIN_ENABLED": False})` 驗證覆寫優先（環境變數仍為 `"1"`）。
  - 關閉狀態的 app：在測試內先 `monkeypatch.delenv("GUIDED_NOTES_PASSWORD_LOGIN")` 後自行 `create_app` 並 `init_db()`，或用覆寫設定，兩種都涵蓋。
  - Google 登入：沿用 `test_google_login.py` 的做法，以 `app.config["GOOGLE_LOGIN_TOKEN_EXCHANGE"]`、`app.config["GOOGLE_LOGIN_ID_TOKEN_VERIFIER"]` 替換函式，並寫一份 repo 外（`tmp_path`）的假 Web client 檔。新檔自行定義所需的小型 helper，不 import 或修改既有測試檔。
- 經檢查，除 `conftest.py` 外沒有既有測試必須修改：`test_foundation.py`、`test_activities.py`、`test_google_login.py` 的帳密登入都使用 `app` fixture（開啟狀態）；`test_quiz.py::test_production_factory_registers_notes_snapshot_adapter` 自建 app 但不登入；`test_classroom_rules.py` 直接寫 session 不走 `/login`。

### D5. 修正 Google 不可用原因字串（`google_login.py` 唯一允許的修改）
`unavailable_reason()` 中「尚未設定環境變數」那一句的結尾「，請改用帳號密碼登入。」改為「，目前無法使用 Google 登入。」。新字串在帳密登入開啟或關閉時都正確，不再暗示帳密登入一定可用；是否可改用帳密登入改由 D3 的開關提示說明。既有測試只斷言「尚未設定環境變數」子字串，不受影響。開始 Google 登入時同一原因會被包進「Google 登入目前無法使用：…」錯誤訊息，語意重複但正確，本次不再調整。
- 替代方案：在 `auth.py` 依開關改寫或截斷原因字串 → 把 Google 模組的文字知識散落到 auth，較脆弱，不採用。

## 與其他模組的介面

| 介面 | 輸入 | 輸出 | 錯誤代碼 |
|---|---|---|---|
| `load_config()` | 環境變數 `GUIDED_NOTES_PASSWORD_LOGIN`（選填） | 設定鍵 `PASSWORD_LOGIN_ENABLED: bool` | 無（選填，缺少即關閉） |
| `create_app(test_config)` | 覆寫設定可含 `PASSWORD_LOGIN_ENABLED` | 覆寫值優先 | — |
| POST `/login` | `csrf_token`、`username`、`password` | 開啟：與現況相同（302 或 401 `LOGIN_FAILED`）；關閉：403 登入頁 | `PASSWORD_LOGIN_DISABLED`（新增）、`LOGIN_FAILED`（既有） |
| GET `/login` | `request.host` | 依開關與 Google 可用性輸出表單／提示 | — |

notes、activities、quiz 只依 `session["teacher_id"]` 判斷教師身分，不讀此開關，介面不變。

## 機敏設定

- `GUIDED_NOTES_PASSWORD_LOGIN` 只是功能開關，不是機敏值；`.env.example` 寫 `0` 作為範例。
- 教師密碼仍只經 `create-teacher` 不回顯提示輸入並以雜湊儲存，不出現在命令參數、repo 或文件。
- secret key、Google OAuth client 檔與 token 的存放方式不變（環境變數指向 repo 外路徑）；新增提示為固定字串，不輸出任何路徑或檔案內容。

## Risks / Trade-offs

- [關閉時 Google 不可用原因文字原本寫「請改用帳號密碼登入」，與關閉狀態矛盾] → 已處理：依 D5 將該句改為「目前無法使用 Google 登入」，開啟帳密登入的方式改由開關提示說明。
- [預設關閉後，沒有 Google 設定的本機環境無法登入教師頁] → 登入頁提示與 README 說明設定 `GUIDED_NOTES_PASSWORD_LOGIN=1`。
- [開關值嚴格比對，使用者寫成 `true` 會以為已開啟] → `.env.example` 註解與 README 明寫「只有 1 才開啟」；登入頁會顯示提示提醒。
- [測試 fixture 預設開啟，可能掩蓋關閉狀態的回歸] → 新測試檔專門以關閉狀態建立 app 驗收。

## Migration Plan

- 部署：更新程式後重新啟動即生效；不需資料庫遷移，既有帳密教師資料保留。
- 需要帳密登入的本機環境：啟動前 `set "GUIDED_NOTES_PASSWORD_LOGIN=1"`。
- 回復：設 `GUIDED_NOTES_PASSWORD_LOGIN=1` 即回到現行行為；或 revert 本 change 的程式變更。

## Spec 同步說明（Purpose）

OpenSpec delta 只能 ADDED／MODIFIED／REMOVED／RENAMED Requirement，delta 中的 `## Purpose` 會被忽略。`teacher-google-login` 主規格 Purpose 的「並與既有的帳號密碼登入並存」須在 sync 時直接編輯主規格，改為：

> 讓教師以 Google 帳號登入及登出本系統；帳號密碼登入預設關閉，只有明確開啟時才與 Google 登入並存（對應 SpecKit 015（移除帳密登入）；預設關閉與保留開關為本組自行決定）。Google 身分以穩定識別對應到教師，登入流程能抵抗竄改與重放，且不影響學生加入及 Google Sheets 授權。

`app-foundation` 的 Purpose「包含教師登入」不涉及帳密並存，不修改。
