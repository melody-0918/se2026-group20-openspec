# Spec Delta

## MODIFIED Requirements

### Requirement: Google 登入與 Sheets 授權各自獨立

Google 登入 SHALL 維持 `openid email profile` 身分授權。登入流程不得取得、保存或取代 Notes 使用的 Sheets 或 Picker 授權。Google 教師需要存取講義時，Notes SHALL 分開確認目前教師及各操作的本人授權。（本組自行決定，D20、D21，對應 SpecKit 007／008）

#### Scenario: Google 教師使用 notes
- **WHEN** Google 教師登入後進入 notes 匯入講義，而 Sheets 授權尚未設定
- **THEN** 系統允許瀏覽課程與講義。教師明確請求讀取來源或回填時，Notes 提示連接本人的 Sheets；選擇雲端入口時另檢查 Picker 授權
- **AND** 系統不使用 Google 登入取得的資料存取 Sheets 或啟動 Picker 授權
- **AND** 教師取消或使用不同 Google 帳號進行講義授權時，原登入身分及原有效的授權仍維持
