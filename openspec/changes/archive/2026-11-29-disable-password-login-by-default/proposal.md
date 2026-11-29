# Proposal

## Why

SpecKit 組已在 SpecKit 015 移除教師帳號密碼登入，只保留 Google 登入；作業要求兩組使用者功能一致，本組目前登入頁仍同時顯示帳密表單與 Google 按鈕，與 SpecKit 不一致。本組改為「帳密登入預設關閉、登入頁只顯示 Google 登入」，並把帳密登入保留為只有明確開啟時才可用的開關，供自動測試與沒有 Google 設定的本機開發使用。

## What Changes

- 新增選填環境變數 `GUIDED_NOTES_PASSWORD_LOGIN`：值剛好為 `"1"` 時開啟帳密登入；未設定、空字串或其他任何值（例如 `"0"`、`"true"`）一律關閉。也可由應用程式建立時的覆寫設定指定。（對應 SpecKit 015（移除帳密登入）；預設關閉與保留開關為本組自行決定）
- **BREAKING**（對使用者可見的預設行為）帳密登入關閉時：
  - 登入頁不顯示帳號密碼表單，只顯示「使用 Google 登入」區塊。
  - 送出帳密登入一律以 HTTP 403、錯誤代碼 `PASSWORD_LOGIN_DISABLED` 與中文訊息「本系統僅提供 Google 登入」拒絕；不查詢帳號、不建立或改變教師登入狀態，即使帳號密碼正確也一樣。
  - Google 登入同時不可用時，登入頁顯示既有的不可用原因，並加一句中文提示「本機測試可設定 `GUIDED_NOTES_PASSWORD_LOGIN=1` 開啟帳密登入」；提示不含任何路徑或憑證內容。
- 帳密登入開啟時：登入頁與帳密登入行為和目前完全相同（帳密表單與 Google 按鈕並存）。
- `flask auth create-teacher` 指令行為不變（關閉時仍可建立帳號，只是無法用來登入）。
- 測試共用 fixture 預設開啟帳密登入，既有測試不需修改；新增測試涵蓋關閉狀態。
- `.env.example` 新增 `GUIDED_NOTES_PASSWORD_LOGIN=0` 與中文註解；README 更新登入說明與 create-teacher 段落。

### 規則來源

| 規則 | 來源 |
|---|---|
| 教師只能以 Google 登入（預設） | 對應 SpecKit 015（移除帳密登入）；兩組功能一致要求 |
| 帳密登入保留為開關、預設關閉、只接受 `"1"` | 本組自行決定 |
| 關閉時回 403 + `PASSWORD_LOGIN_DISABLED` | 本組自行決定 |
| 教師獨立登入、只能管理自己的活動 | D04（不變） |
| Google 登入的授權、ID token 驗證、首次登入建立教師、session 重建、登出 | 本組自行決定，對應 SpecKit 007（不變） |
| 學生以加入碼加入、不需登入 | D04、D22（不變） |

## Out of Scope

- 不刪除帳密登入程式、`teachers.password_hash` 欄位或 `create-teacher` 指令。
- 不修改 Google 登入流程本身；`google_login.py` 唯一例外是 `unavailable_reason()` 中「尚未設定環境變數」那一句字串，將「，請改用帳號密碼登入。」改為「，目前無法使用 Google 登入。」，其他任何地方不動。
- 不修改 `notes*.py`、`results_csv.py`、`db.py`、`activities.py`、`quiz.py`；`google_login.py` 只改上述一行字串。
- 學生加入課堂流程不受影響。
- 不做 Drive Picker、講評牆或任何介面改版。
- 不修改 `tests/conftest.py` 以外的既有測試。

## Capabilities

### New Capabilities

（無）

### Modified Capabilities

- `app-foundation`：新增「帳密登入開關」需求；修改「教師帳號建立與密碼儲存」「教師登入與登出」，使帳密登入只在開關開啟時可用，並新增關閉時的情境。
- `teacher-google-login`：修改「登入頁提供 Google 登入入口並顯示可用狀態」「Google 教師無法以帳號密碼登入」，把帳密並存改為「帳密登入開啟時」才成立；新增「帳密登入關閉時 Google 登入照常運作」。Purpose 的「並存」字樣於 sync 時直接修改主規格（delta 不能改 Purpose，見 design.md）。

## Impact

- 程式：`guided_notes/google_login.py`（僅「尚未設定環境變數」原因字串一行）、`guided_notes/config.py`（讀取開關）、`guided_notes/auth.py`（登入頁渲染與 POST /login 分支）、`guided_notes/templates/login.html`（依開關顯示表單與提示）。
- 測試：`tests/conftest.py` 的 `app` fixture 加 `monkeypatch.setenv("GUIDED_NOTES_PASSWORD_LOGIN", "1")`；新增 `tests/test_password_login_toggle.py`。
- 文件：`.env.example`、`README.md`。
- 介面：POST `/login` 新增錯誤代碼 `PASSWORD_LOGIN_DISABLED`（HTTP 403）。無新增套件、無資料庫變更。
