## ADDED Requirements

### Requirement: 帳密登入開關預設關閉
系統 SHALL 以選填環境變數 `GUIDED_NOTES_PASSWORD_LOGIN` 決定是否開啟教師帳號密碼登入：只有值剛好為 `1` 時開啟；未設定、空字串或其他任何值一律關閉。建立應用程式時的覆寫設定 SHALL 可直接指定開啟或關閉，並優先於環境變數。學生加入課堂不受此開關影響。（對應 SpecKit 015（移除帳密登入）；預設關閉與保留開關為本組自行決定）

#### Scenario: 未設定開關
- **WHEN** 啟動時未設定 `GUIDED_NOTES_PASSWORD_LOGIN`
- **THEN** 帳密登入為關閉狀態

#### Scenario: 開關值不是 1
- **WHEN** `GUIDED_NOTES_PASSWORD_LOGIN` 的值為 `true`、`0` 或空字串
- **THEN** 帳密登入為關閉狀態

#### Scenario: 開關值為 1
- **WHEN** `GUIDED_NOTES_PASSWORD_LOGIN` 的值為 `1`
- **THEN** 帳密登入為開啟狀態

#### Scenario: 覆寫設定指定開關
- **WHEN** 建立應用程式時以覆寫設定指定帳密登入開啟或關閉
- **THEN** 系統依覆寫設定決定帳密登入狀態，不論環境變數為何

## MODIFIED Requirements

### Requirement: 教師帳號建立與密碼儲存
系統 SHALL 透過命令列建立教師帳號，密碼 SHALL 以不回顯提示輸入並再次確認，不得由命令參數提供；系統 SHALL 以不可逆密碼雜湊儲存密碼。建立指令不論帳密登入開關為何都可使用，但建立的帳號只在帳密登入開啟時可用於登入。（D04；本組自行決定；開關條件對應 SpecKit 015（移除帳密登入）；預設關閉與保留開關為本組自行決定）

#### Scenario: 建立教師帳號
- **WHEN** 使用者透過命令列提供教師帳號，並依不回顯提示輸入兩次相同密碼
- **THEN** 帳號在帳密登入開啟時可供登入，資料庫保存的密碼欄位不是原始密碼

#### Scenario: 密碼確認不一致
- **WHEN** 使用者兩次輸入的密碼不一致
- **THEN** 指令拒絕建立帳號並提示重新執行，資料庫不新增任何資料

#### Scenario: 帳密登入關閉時建立帳號
- **WHEN** 帳密登入關閉時，使用者透過命令列建立教師帳號並輸入兩次相同密碼
- **THEN** 指令照常建立帳號並回報完成
- **AND** 以該帳號密碼提交登入時，系統以 `PASSWORD_LOGIN_DISABLED` 拒絕（對應 SpecKit 015（移除帳密登入）；預設關閉與保留開關為本組自行決定）

### Requirement: 教師登入與登出
系統 SHALL 以 session cookie 保存教師登入狀態，並在登出後使登入狀態失效。帳密登入開啟時，教師可用帳號密碼登入；帳密登入關閉時，登入頁 SHALL 不顯示帳號密碼表單，且任何帳密登入提交 SHALL 以 HTTP 403、錯誤代碼 `PASSWORD_LOGIN_DISABLED` 及說明本系統僅提供 Google 登入的中文訊息拒絕，不查詢帳號，也不建立或改變教師登入狀態。（D04；本組自行決定；開關條件對應 SpecKit 015（移除帳密登入）；預設關閉與保留開關為本組自行決定）

#### Scenario: 正確密碼登入
- **WHEN** 帳密登入開啟時，教師以已建立帳號及正確密碼提交登入
- **THEN** 系統建立登入狀態並導向教師頁

#### Scenario: 錯誤密碼登入
- **WHEN** 帳密登入開啟時，教師以無效帳號或錯誤密碼提交登入
- **THEN** 系統拒絕登入並顯示不透露帳號是否存在的一般錯誤訊息

#### Scenario: 登出
- **WHEN** 已登入教師提出登出請求
- **THEN** 系統清除登入狀態，後續教師頁請求視為未登入

#### Scenario: 帳密登入關閉時的登入頁
- **WHEN** 未設定 `GUIDED_NOTES_PASSWORD_LOGIN`，使用者開啟教師登入頁
- **THEN** 頁面沒有帳號密碼表單，只顯示「使用 Google 登入」區塊（對應 SpecKit 015（移除帳密登入）；預設關閉與保留開關為本組自行決定）

#### Scenario: 帳密登入關閉時以正確帳密提交
- **WHEN** 未設定 `GUIDED_NOTES_PASSWORD_LOGIN`，有人以已建立帳號及正確密碼並附有效 CSRF token 提交帳密登入
- **THEN** 系統回傳 HTTP 403 的登入頁，顯示錯誤代碼 `PASSWORD_LOGIN_DISABLED` 及說明本系統僅提供 Google 登入的中文訊息，且不建立教師登入狀態
- **AND** 之後開啟教師首頁仍被導向教師登入頁（對應 SpecKit 015（移除帳密登入）；預設關閉與保留開關為本組自行決定）

#### Scenario: 帳密登入關閉時以錯誤或不存在帳號提交
- **WHEN** 帳密登入關閉時，有人以不存在的帳號或錯誤密碼提交帳密登入
- **THEN** 回應與以正確帳密提交時相同（HTTP 403、`PASSWORD_LOGIN_DISABLED`），不透露帳號是否存在（對應 SpecKit 015（移除帳密登入）；預設關閉與保留開關為本組自行決定）
