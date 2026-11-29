# teacher-google-login Specification

## Purpose

讓教師以 Google 帳號登入及登出本系統；帳號密碼登入預設關閉，只有明確開啟時才與 Google 登入並存（對應 SpecKit 015（移除帳密登入）；預設關閉與保留開關為本組自行決定）。Google 身分以穩定識別對應到教師，登入流程能抵抗竄改與重放，且不影響學生加入及 Google Sheets 授權。

## Requirements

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

### Requirement: Google 授權請求只要求必要範圍並附帶防護參數
開始 Google 登入 SHALL 是帶有效 CSRF token 的狀態變更請求。系統 SHALL 導向 Google 授權頁，請求範圍只有 `openid`、`email`、`profile`，並附帶一次性的 `state`、`nonce`、以 S256 計算的 PKCE `code_challenge`，以及 `prompt=select_account`。（本組自行決定，對應 SpecKit 007）

#### Scenario: 開始 Google 登入
- **WHEN** 教師在 Google 登入可用時按下「使用 Google 登入」
- **THEN** 系統導向 Google 授權網址，網址的 scope 解析後只有 `openid`、`email`、`profile` 三項，並包含 `state`、`nonce`、`code_challenge`、`code_challenge_method=S256` 與 `prompt=select_account`

#### Scenario: 缺少 CSRF token
- **WHEN** 開始 Google 登入的請求缺少或帶有無效的 CSRF token
- **THEN** 系統拒絕請求，不建立登入嘗試，也不導向 Google

#### Scenario: Google 登入不可用時直接送出開始請求
- **WHEN** Google 登入不可用，卻仍送出開始請求
- **THEN** 系統回到登入頁並顯示 `GOOGLE_LOGIN_UNAVAILABLE` 與中文說明，不導向 Google

### Requirement: 重新導向 URI 依教師目前使用的網址選擇
系統 SHALL 依教師開始登入時的網址選用相同 host 的重新導向 URI，只允許 `http://127.0.0.1:5000/auth/google/callback` 與 `http://localhost:5000/auth/google/callback`，並在 token 交換時使用同一個 URI。（本組自行決定，對應 SpecKit 007）

#### Scenario: 以 127.0.0.1 開始登入
- **WHEN** 教師在 `http://127.0.0.1:5000` 開始 Google 登入
- **THEN** 授權請求與 token 交換都使用 `http://127.0.0.1:5000/auth/google/callback`

#### Scenario: 以 localhost 開始登入
- **WHEN** 教師在 `http://localhost:5000` 開始 Google 登入
- **THEN** 授權請求與 token 交換都使用 `http://localhost:5000/auth/google/callback`

### Requirement: 每次登入嘗試只能完成一次且限同一瀏覽器
callback SHALL 只在 `state` 對應本瀏覽器開始、尚未使用且未過期的登入嘗試時繼續。任何 callback 一旦對應到某個嘗試，該嘗試即被消耗；之後同一 `state` 再次送達，一律拒絕。（本組自行決定，對應 SpecKit 007）

#### Scenario: state 不符
- **WHEN** callback 的 `state` 缺少、遭竄改，或不對應任何登入嘗試
- **THEN** 系統不登入、不建立教師，登入頁顯示 `GOOGLE_LOGIN_FAILED` 與可重試的中文提示

#### Scenario: 重送已使用過的 callback
- **WHEN** 已成功登入的 callback 網址再次被送出
- **THEN** 系統拒絕登入並顯示 `GOOGLE_LOGIN_FAILED`，不建立教師，也不改變目前 session 的登入狀態

#### Scenario: 他人瀏覽器開始的登入嘗試
- **WHEN** callback 的 `state` 屬於另一個瀏覽器 session 開始的登入嘗試
- **THEN** 系統拒絕登入並顯示 `GOOGLE_LOGIN_FAILED`，且該嘗試之後也不能再使用

#### Scenario: 登入嘗試過期
- **WHEN** 開始登入超過 10 分鐘後才收到 callback
- **THEN** 系統拒絕登入並顯示 `GOOGLE_LOGIN_EXPIRED` 與可重試的中文提示

### Requirement: 取消或驗證失敗時不建立教師也不登入
在 Google 頁面取消、token 交換失敗或 ID token 驗證失敗時，系統 SHALL 回到登入頁並以錯誤代碼及中文說明提示可重新嘗試，不得建立教師或寫入教師登入狀態。（本組自行決定，對應 SpecKit 007）

#### Scenario: 在 Google 頁面取消
- **WHEN** 教師在 Google 授權頁按取消，Google 帶著有效的 `state` 與 `error=access_denied` 回到 callback
- **THEN** 登入頁顯示 `GOOGLE_LOGIN_CANCELLED` 與重新按「使用 Google 登入」的提示，教師數量不變，也未登入

#### Scenario: token 交換失敗
- **WHEN** 授權碼交換 token 時發生網路錯誤、回應失敗或沒有 ID token
- **THEN** 登入頁顯示 `GOOGLE_LOGIN_FAILED`，教師數量不變，也未登入

### Requirement: 系統完整驗證 Google ID token
系統 SHALL 只在 ID token 通過以下檢查時採信其身分：Google 簽章有效、`aud` 等於本系統 client ID、`iss` 為 Google、尚未過期、`nonce` 等於該登入嘗試的 nonce，且 `sub` 不為空。（本組自行決定，對應 SpecKit 007）

#### Scenario: ID token 有效
- **WHEN** 換得的 ID token 通過簽章、`aud`、`iss`、`exp` 與 `nonce` 檢查且含 `sub`
- **THEN** 系統以該身分繼續登入

#### Scenario: ID token 無效
- **WHEN** ID token 簽章無效、`aud` 不符、`iss` 不是 Google、已過期、`nonce` 不符，或缺少 `sub`
- **THEN** 系統拒絕登入並顯示 `GOOGLE_LOGIN_FAILED`，不建立教師

### Requirement: 以 Google 驗證後的穩定識別對應教師
系統 SHALL 以 ID token 的 `sub` 搭配正規化後的 issuer 識別教師，不以 email 或顯示名稱判斷，也不依 email 合併帳號。第一次登入建立新教師並進入空白的課程管理，之後以相同識別登入回到同一位教師。（本組自行決定，對應 SpecKit 007）

#### Scenario: Google 首次登入
- **WHEN** 一個從未登入過的 Google 身分完成登入
- **THEN** 系統建立一位新教師並導向教師首頁，該教師的課程列表為空

#### Scenario: 登出後再次登入
- **WHEN** 已建立過課程的 Google 教師登出後，以同一 Google 帳號再次登入
- **THEN** 系統回到同一位教師，課程列表顯示原本的課程，且不新增教師

#### Scenario: email 改變但 sub 相同
- **WHEN** 同一 `sub` 再次登入時 email 已不同，或 `iss` 以 `accounts.google.com` 與 `https://accounts.google.com` 兩種寫法出現
- **THEN** 系統視為同一位教師，只更新顯示用的 email

#### Scenario: email 相同但 sub 不同
- **WHEN** 兩個不同 `sub` 的 ID token 帶有相同 email
- **THEN** 系統視為兩位不同的教師，不合併資料

### Requirement: 並行首次登入不重複建立教師
同一 Google 身分同時完成多個首次登入時，系統 SHALL 只建立一位教師，所有請求都登入為該教師。（本組自行決定，對應 SpecKit 007）

#### Scenario: 兩個不同瀏覽器 session 同時完成首次登入
- **WHEN** 同一 Google 身分在兩個不同瀏覽器 session 的登入嘗試幾乎同時通過驗證，且資料庫中尚無該身分
- **THEN** 系統只新增一位教師與一筆身分對應，兩個 session 都以同一 `teacher_id` 登入

#### Scenario: 同一瀏覽器先後開始兩次 Google 登入
- **WHEN** 同一瀏覽器先後開始兩次 Google 登入，兩次的 callback 都送達
- **THEN** 只有最後開始的那次可以完成登入；較早那次回到登入頁並顯示 `GOOGLE_LOGIN_FAILED` 與重試提示，且不論兩個 callback 的到達順序，都不影響最後那次登入

### Requirement: Google 教師只能存取自己的資料
Google 教師 SHALL 與帳密教師使用相同的教師權限檢查，只能存取自己的課程、講義、活動與回填資料。（本組自行決定，對應 SpecKit 007；權限沿用 D04）

#### Scenario: 兩位 Google 教師互相隔離
- **WHEN** 兩個不同 Google 帳號各自登入並建立課程，其中一位直接開啟另一位的課程或課堂網址
- **THEN** 各自的課程列表只顯示自己的課程，開啟對方網址時被拒絕且不洩漏資源內容

#### Scenario: Google 教師與帳密教師互相隔離
- **WHEN** Google 教師與帳密教師各自建立課程
- **THEN** 雙方都看不到對方的課程，直接開啟對方課堂網址時被拒絕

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

### Requirement: 登入成功時重建教師 session
Google 登入成功時，系統 SHALL 先清除原有 session 內容，再寫入新教師身分，不得沿用登入前 session 中的教師身分或登入嘗試資料。（本組自行決定，對應 SpecKit 007）

#### Scenario: 已登入其他教師時完成 Google 登入
- **WHEN** 瀏覽器原本以帳密教師登入，接著完成 Google 登入
- **THEN** session 只代表 Google 教師，原帳密教師身分不再有效

### Requirement: 教師首頁顯示目前登入身分
教師首頁 SHALL 顯示目前登入身分並提供登出：Google 教師顯示其 email（沒有 email 時顯示「Google 教師」），帳密教師顯示其帳號。（本組自行決定，對應 SpecKit 007）

#### Scenario: Google 教師查看首頁
- **WHEN** Google 教師登入後開啟教師首頁
- **THEN** 頁面顯示該教師的 email 與登出按鈕

#### Scenario: 帳密教師查看首頁
- **WHEN** 帳密教師登入後開啟教師首頁
- **THEN** 頁面顯示其帳號與登出按鈕

### Requirement: 登出只撤銷本系統的教師身分
教師登出 SHALL 只撤銷本系統的教師登入狀態，不影響同一瀏覽器的學生加入證明，也不得在頁面宣稱已登出 Google 帳號。（本組自行決定，對應 SpecKit 007）

#### Scenario: 同一瀏覽器有學生加入紀錄時登出
- **WHEN** 同一瀏覽器已以學生身分加入課堂，教師接著登出
- **THEN** 教師頁面視為未登入，學生頁仍以原組別顯示課堂狀態

#### Scenario: 登出後的提示
- **WHEN** Google 教師登出
- **THEN** 頁面不包含已登出 Google 帳號的文字

### Requirement: Google 登入不暴露憑證且不全域放寬安全檢查
系統 SHALL 不在頁面、錯誤訊息或日誌中輸出 OAuth client 檔內容、client secret、授權碼或 token，且不得以全域設定關閉 OAuth 函式庫的 HTTPS 或 scope 檢查。（本組自行決定，對應 SpecKit 007）

#### Scenario: 登入失敗時的輸出
- **WHEN** Google 登入在任何步驟失敗
- **THEN** 頁面與日誌只包含錯誤代碼、中文說明或例外類別，不含 client secret、授權碼或 token

#### Scenario: 不設定全域放寬
- **WHEN** 完成一次 Google 登入流程
- **THEN** 系統不以全域設定關閉 OAuth 函式庫的 HTTPS 或 scope 檢查

### Requirement: 登入嘗試資料在使用後不保留驗證秘密
登入嘗試一旦被消耗（成功、取消、失敗或重放），系統 SHALL 清除該嘗試的 nonce 與 PKCE verifier。開始新的登入時，系統 SHALL 刪除所有已過期的登入嘗試。（本組自行決定，對應 SpecKit 007）

#### Scenario: 嘗試被消耗
- **WHEN** 任一 callback 對應到某個登入嘗試，不論最終成功、取消或失敗
- **THEN** 該嘗試不再保存 nonce 與 PKCE verifier

#### Scenario: 開始新登入時清理過期嘗試
- **WHEN** 資料庫中有已過期的登入嘗試，教師開始新的 Google 登入
- **THEN** 已過期的嘗試被刪除，未過期的嘗試保留

### Requirement: Google 登入與 Sheets 授權各自獨立

Google 登入 SHALL 維持 `openid email profile` 身分授權。登入流程不得取得、保存或取代 Notes 使用的 Sheets 或 Picker 授權。Google 教師需要存取講義時，Notes SHALL 分開確認目前教師及各操作的本人授權。（本組自行決定，D20、D21，對應 SpecKit 007／008）

#### Scenario: Google 教師使用 notes
- **WHEN** Google 教師登入後進入 notes 匯入講義，而 Sheets 授權尚未設定
- **THEN** 系統允許瀏覽課程與講義。教師明確請求讀取來源或回填時，Notes 提示連接本人的 Sheets；選擇雲端入口時另檢查 Picker 授權
- **AND** 系統不使用 Google 登入取得的資料存取 Sheets 或啟動 Picker 授權
- **AND** 教師取消或使用不同 Google 帳號進行講義授權時，原登入身分及原有效的授權仍維持

### Requirement: 帳密登入關閉時 Google 登入照常運作
帳密登入關閉時，Google 登入 SHALL 維持本規格其他需求定義的全部行為（授權範圍與防護參數、ID token 驗證、首次登入建立教師、session 重建、登出），Google 登入失敗或取消後回到的登入頁 SHALL 同樣不顯示帳號密碼表單。（對應 SpecKit 015（移除帳密登入）；預設關閉與保留開關為本組自行決定；Google 登入規則沿用 SpecKit 007）

#### Scenario: 帳密登入關閉時完成 Google 登入
- **WHEN** 未設定 `GUIDED_NOTES_PASSWORD_LOGIN` 且 Google 登入可用，一個從未登入過的 Google 身分完成登入
- **THEN** 系統建立一位新教師並導向教師首頁

#### Scenario: 帳密登入關閉時 Google 登入失敗
- **WHEN** 未設定 `GUIDED_NOTES_PASSWORD_LOGIN`，教師在 Google 授權頁取消或 callback 驗證失敗
- **THEN** 登入頁顯示對應的 Google 錯誤代碼與中文說明，頁面沒有帳號密碼表單，教師未登入
