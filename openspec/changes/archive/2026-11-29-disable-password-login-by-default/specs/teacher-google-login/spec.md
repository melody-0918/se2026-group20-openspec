## ADDED Requirements

### Requirement: 帳密登入關閉時 Google 登入照常運作
帳密登入關閉時，Google 登入 SHALL 維持本規格其他需求定義的全部行為（授權範圍與防護參數、ID token 驗證、首次登入建立教師、session 重建、登出），Google 登入失敗或取消後回到的登入頁 SHALL 同樣不顯示帳號密碼表單。（對應 SpecKit 015（移除帳密登入）；預設關閉與保留開關為本組自行決定；Google 登入規則沿用 SpecKit 007）

#### Scenario: 帳密登入關閉時完成 Google 登入
- **WHEN** 未設定 `GUIDED_NOTES_PASSWORD_LOGIN` 且 Google 登入可用，一個從未登入過的 Google 身分完成登入
- **THEN** 系統建立一位新教師並導向教師首頁

#### Scenario: 帳密登入關閉時 Google 登入失敗
- **WHEN** 未設定 `GUIDED_NOTES_PASSWORD_LOGIN`，教師在 Google 授權頁取消或 callback 驗證失敗
- **THEN** 登入頁顯示對應的 Google 錯誤代碼與中文說明，頁面沒有帳號密碼表單，教師未登入

## MODIFIED Requirements

### Requirement: 登入頁提供 Google 登入入口並顯示可用狀態
教師登入頁 SHALL 提供「使用 Google 登入」按鈕。只有在 Google Web OAuth client 檔路徑已設定、檔案存在且位於 repo 外，且目前網址為 `http://127.0.0.1:5000` 或 `http://localhost:5000` 時，按鈕才可使用。不可用時，按鈕 SHALL 停用或隱藏並以中文說明原因；帳密登入開啟時，帳號密碼登入不受影響；帳密登入關閉時，頁面 SHALL 另以中文提示本機測試可設定 `GUIDED_NOTES_PASSWORD_LOGIN=1` 開啟帳密登入，提示不得包含路徑或憑證內容。（本組自行決定，對應 SpecKit 007；帳密登入條件對應 SpecKit 015（移除帳密登入），預設關閉與保留開關為本組自行決定）

#### Scenario: 已設定 Google 登入
- **WHEN** 已設定 OAuth client 檔路徑且檔案位於 repo 外，帳密登入開啟時，教師以 `http://localhost:5000` 開啟登入頁
- **THEN** 頁面顯示可使用的「使用 Google 登入」按鈕，並同時顯示帳號密碼登入表單

#### Scenario: 未設定環境變數
- **WHEN** 未設定 OAuth client 檔路徑的環境變數，教師開啟登入頁
- **THEN** 頁面沒有可使用的 Google 按鈕，並以中文說明尚未設定 Google 登入
- **AND** 帳密登入開啟時，教師仍可用正確的帳號密碼登入並進入教師首頁

#### Scenario: 憑證檔不存在或位於 repo 內
- **WHEN** 環境變數指向不存在的檔案，或指向 repo 內的檔案
- **THEN** Google 按鈕不可使用，說明中不顯示檔案內容

#### Scenario: 使用不支援的網址開啟
- **WHEN** 教師以兩個允許網址以外的 host 開啟登入頁
- **THEN** Google 按鈕不可使用，並提示改用 `http://127.0.0.1:5000` 或 `http://localhost:5000`

#### Scenario: 帳密登入關閉且 Google 登入可用
- **WHEN** 未設定 `GUIDED_NOTES_PASSWORD_LOGIN`，已設定 OAuth client 檔路徑且檔案位於 repo 外，教師以 `http://localhost:5000` 開啟登入頁
- **THEN** 頁面只顯示可使用的「使用 Google 登入」按鈕，沒有帳號密碼表單，也沒有開啟帳密登入的提示（對應 SpecKit 015（移除帳密登入）；預設關閉與保留開關為本組自行決定）

#### Scenario: 帳密登入關閉且 Google 登入不可用
- **WHEN** 未設定 `GUIDED_NOTES_PASSWORD_LOGIN`，且 Google 登入因未設定 OAuth client 檔、檔案不存在、檔案位於 repo 內或網址不支援而不可用，教師開啟登入頁
- **THEN** 頁面顯示既有的 Google 不可用原因，並以中文提示本機測試可設定 `GUIDED_NOTES_PASSWORD_LOGIN=1` 開啟帳密登入
- **AND** 頁面沒有帳號密碼表單，提示與原因中不含任何檔案路徑或憑證內容（對應 SpecKit 015（移除帳密登入）；預設關閉與保留開關為本組自行決定）

### Requirement: Google 教師無法以帳號密碼登入
由 Google 登入建立的教師 SHALL 沒有可用的密碼，任何帳號密碼組合都不能登入為 Google 教師。帳密教師的建立行為維持不變；帳密登入開啟時，帳密教師的登入行為維持不變；帳密登入關閉時，任何帳密提交都以 `PASSWORD_LOGIN_DISABLED` 拒絕。命令列不得建立與 Google 教師保留格式相同的帳號。（本組自行決定，對應 SpecKit 007；帳密登入條件對應 SpecKit 015（移除帳密登入），預設關閉與保留開關為本組自行決定）

#### Scenario: 以 Google 教師的內部帳號嘗試帳密登入
- **WHEN** 帳密登入開啟時，有人以 Google 教師在系統中的帳號名稱及任意密碼提交帳密登入
- **THEN** 系統以 `LOGIN_FAILED` 拒絕，訊息與一般帳密錯誤相同

#### Scenario: 帳密教師與 Google 教師並存
- **WHEN** 帳密登入開啟時，資料庫同時有帳密教師與 Google 教師
- **THEN** 帳密教師仍可用原帳號密碼登入，Google 教師仍可用 Google 登入，雙方不會登入成對方

#### Scenario: 命令列建立保留格式的帳號
- **WHEN** 操作者以 `google:` 開頭的帳號名稱執行建立教師指令
- **THEN** 指令拒絕建立並說明該前綴保留給 Google 教師

#### Scenario: 帳密登入關閉時以 Google 教師的內部帳號嘗試帳密登入
- **WHEN** 帳密登入關閉時，有人以 Google 教師在系統中的帳號名稱及任意密碼提交帳密登入
- **THEN** 系統以 HTTP 403 與 `PASSWORD_LOGIN_DISABLED` 拒絕，訊息與其他帳密提交相同，且不建立教師登入狀態（對應 SpecKit 015（移除帳密登入）；預設關閉與保留開關為本組自行決定）
