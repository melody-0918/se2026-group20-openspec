# Spec Delta

## ADDED Requirements

### Requirement: 課程內提供 Google Picker 與貼連結雙入口（R02、D15、D17、D19、D21）

系統 SHALL 在教師課程的講義管理提供「＋匯入講義」，讓 Google 教師選擇 Google Picker 或貼上 Google Sheets 連結。Picker MUST 只允許單選一份原生 Google Sheets。兩個入口 SHALL 接續共用的分頁、命名、辨識、預覽及確認保存流程。

#### Scenario: 只瀏覽或展開選單
- **WHEN** 教師瀏覽講義清單、展開匯入選單或以鍵盤關閉選單
- **THEN** 系統保留目前課程，且不自動啟動 Google 授權或選檔

#### Scenario: 從雲端選擇 Google Sheets
- **WHEN** Google 教師明確選擇雲端入口且本人授權有效
- **THEN** 系統允許單選一份可存取的原生 Google Sheets，接續分頁選擇
- **AND** 非 Google Sheets、已移入垃圾桶或不可存取的檔案不得產生可保存預覽

#### Scenario: 兩個入口預覽並保存同一份講義
- **WHEN** Google 教師經任一入口讀取同一試算表，在同一課程選取分頁並輸入名稱
- **THEN** 系統顯示該分頁的固定題號、題數、小題與全文預覽，教師確認後才保存
- **AND** 同教師、課程、試算表和分頁共用同一講義版本序列

### Requirement: 授權與匯入流程隔離教師與課程（R01、R02、D04、D15、D21）

系統 MUST 把授權、選檔、預覽及確認保存綁定發起的教師、登入狀態、課程與來源流程。授權與失效處理 SHALL 保留教師登入和已保存的版本。

#### Scenario: 授權或選檔取消及權限不足
- **WHEN** 教師取消授權或選檔、彈窗被阻擋、來源權限不足，或 Google 帳號與目前教師不符
- **THEN** 系統不保存講義版本、不切換教師，並提示回到原課程重試或自行改貼連結

#### Scenario: 舊請求晚到或跨教師與課程
- **WHEN** 授權或選檔已過期、被重放，或教師登出、切換帳號／課程後嘗試以舊結果保存
- **THEN** 系統拒絕錯誤歸屬的回應，提示重新開始，不揭露他人講義或產生可用版本

#### Scenario: 改選分頁或重新確認
- **WHEN** 教師明確改選分頁或名稱，或因網路重試再送出同一已確認的預覽
- **THEN** 改選會失效舊預覽；同一已確認預覽只返回原保存版本

## MODIFIED Requirements

### Requirement: 獨立授權 Google Sheets 存取（R02、R10）

匯入與回填 MUST 檢查教師、有效授權及來源操作所需權限。Google 教師 SHALL 透過與登入身分相符的個別 Sheets 授權讀寫兩入口及既有講義；Picker SHALL 使用與該教師身分相符的另一組窄權限授權。Refresh token 及授權秘密 MUST 保留於伺服器。帳密教師 SHALL 以既有本機 Desktop 授權使用貼連結匯入及回填。（D04、D15、D20、D21）

系統不得在一般請求中啟動 Google 登入，或將機敏授權資料顯示在回應中。教師明確發起的專用授權請求才可導向 Google。經驗證的 Picker 專用端點僅向當前教師的選檔元件交付窄權限、短效的 Picker access token，回應 MUST 禁止快取。Sheets access token、refresh token、OAuth client secret 及加密金鑰 MUST 留在伺服器端。

#### Scenario: 授權失效或存取遭拒
- **WHEN** 教師請求匯入或回填，但 Sheets 授權已失效，或 Google 帳號沒有相應來源權限
- **THEN** 系統停止操作，區分重新連接本人授權、重新執行 Desktop 授權及來源權限不足，並等教師採取明確動作後再續行
- **AND** 一般匯入或回填請求不會啟動 Google 登入，通知只顯示操作指引

#### Scenario: Google 教師的 Picker 或 Sheets 授權各自有效
- **WHEN** Google 教師使用雲端選檔、貼連結或既有回填，且該操作所需的本人授權仍有效
- **THEN** 系統使用本人對應授權直接繼續，不要求每次重新登入或同意
- **AND** Picker 僅取得本人窄範圍的短期 access token；Sheets 讀寫不使用共用 Desktop token

#### Scenario: Picker 回傳不符範圍的授權
- **WHEN** Picker 專用授權未授予必要權限，或包含廣域 Sheets、Drive 或未知 scope
- **THEN** 系統拒絕將該憑證交給瀏覽器，保留同一教師的 Sheets 授權及貼連結入口

#### Scenario: 檔案可讀但不可回填
- **WHEN** 已取得本人授權的教師選取只具讀取權限的試算表，之後嘗試確認回填
- **THEN** 系統允許按既有流程匯入，回填依原來源權限拒絕，不把可讀可選視為可寫

#### Scenario: 帳密教師使用既有 Desktop 授權
- **WHEN** 本機已開啟帳密登入（`GUIDED_NOTES_PASSWORD_LOGIN=1`），帳密教師登入後從自己的課程貼連結匯入或對已結算活動確認回填
- **THEN** 系統沿用本機 Desktop 授權及原有結果，不要求教師切換 Google 登入

#### Scenario: 升級後重新開啟舊資料
- **WHEN** 含有教師、課程、活動或講義版本的既有環境加入雙入口匯入
- **THEN** 已保存資料與活動的固定講義版本保持可讀。需要再次取得來源時，按教師身分檢查原有權限
