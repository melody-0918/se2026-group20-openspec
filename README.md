# se2026-group20-openspec

軟體工程期末專題：Vibe Coding 課堂搶答系統（OpenSpec 組）。此 repo 提供本機 Flask 共用骨架、教師登入、Guided Notes 匯入與回填、課程／課堂／活動階段，以及 quiz 作答、順位、結算與結果。

- 同大組 SpecKit 小組：[Afra0704/se2026-group20-speckit](https://github.com/Afra0704/se2026-group20-speckit)
- 共同需求與決策紀錄：[shared-requirements.md](https://github.com/Afra0704/se2026-group20-speckit/blob/master/docs/shared-requirements.md)

## 技術與模組

使用 Python 3.13、Flask app factory、Jinja、原生 JavaScript、SQLite，只在本機執行。`notes`、`activities`、`quiz` 各自以 Blueprint 掛載。activities 提供教師課程與課程清單關聯、課堂加入碼、學生加入證明、活動階段與狀態同步；notes 提供 Google Sheets 匯入與回填，並透過 `NOTES_COURSE_ACCESS` 與 activities 完成課程授權接線。quiz 提供按題號整組提交、成功重送、受理順位、教師與學生結果，以及 Notes 結算快照（`NOTES_ENDED_SNAPSHOT`）。CSV 匯出本身由組員 A 負責。

Foundation 的 `list_available_catalogs(teacher_id)` 和 `get_catalog(teacher_id, import_id, import_version)` 提供固定版本題目結構；quiz 不直接讀 Notes 資料表。正式模式另使用 `get_course_catalog()` 取得題目及小題顯示文字；示範模式只顯示題號與小題標號。摘要欄位與題目結構見 [Foundation 規格](openspec/specs/app-foundation/spec.md)。正式講義可用 `GUIDED_NOTES_DEMO_CATALOG=0` 驗收，設為 `1` 則可用含題組與單題的示範清單，無需 Google 憑證。參照 [Notes 整合設計](openspec/changes/archive/2026-11-28-add-guided-notes-import-writeback/design.md)。教師登入後建立課程，從課程頁點選「匯入／管理講義」進入 notes；匯入完成後返回課程頁加入該講義版本，再建立課堂及活動；活動固定題目版本。正式模式只顯示該課程已匯入的講義版本。新課堂加入碼為兩個大寫英文字母加三位數字（例如 `AB123`），輸入時大小寫與前後空白皆可；關課後加入碼立即釋放供新課堂使用，舊學生加入證明仍屬原課堂。同堂正規化後同名組別共用 team，但各瀏覽器以 HttpOnly 加入證明 cookie 恢復原組別。同一瀏覽器在同一開放課堂只能有一個組別，改加入同堂其他組會被拒絕（`TEAM_ALREADY_JOINED`）。教師可在課堂控制頁建立、開始或結束活動，同堂最多一個未結束（準備中或搶答中）活動，須先結束才能建立下一個，準備中活動可直接結束；教師課堂頁顯示各組在線人數（同一瀏覽器多分頁算 1 人，學生頁每秒心跳、4 秒無心跳視為離線、關頁主動通知離開；背景分頁被瀏覽器降頻時可能短暫顯示離線）。學生約每秒輪詢，目前活動區顯示唯一未結束活動，否則顯示最近結束的活動，皆無才等候；課堂開放時，目前活動下方的「本堂歷史結果」列出本堂其他已結束活動。準備中學生可看固定版本題目，搶答中可填答。每題或題組須一次填妥所有答案，每小題不得空白且上限 200 字；同組成功重送會取代答案並重新排序，同次請求重試則不重複受理。送答結果未知（例如網路中斷或逾時）時畫面顯示「重試」，重試只送出原本那一次的答案。教師可在頁面查看答案與順位，活動結束後檢視勝組並透過活動識別碼進入同課程 Notes 回填。教師也可在已結束活動旁直接按「預覽回填講義」查看該活動的回填預覽，不需手動輸入活動識別碼。回填預覽會分開提示「活動尚未結束」與「結算尚未完成」；所有題目都沒有勝組時停用確認回填（對應 SpecKit #19 C1-B、C1-C）。學生搶答中只看到自己的送出狀態，結束後看到勝組答案及自己組答案／順位（晚加入的學生也可在歷史結果看到）；關課後只顯示「課堂已結束」及「加入其他課堂」按鈕。教師可在活動結束後挑選同一題的數份答案，以「答案 A／B…」匿名公開到學生畫面講評，講評中學生結果暫停顯示（對應 SpecKit 016）。quiz 寫入答案時在同一 SQLite 連線以 `BEGIN IMMEDIATE` 開啟交易，先呼叫 activities 的 `assert_submission_eligible(connection, classroom_id, activity_id, team_id, question_id)`，再在同一交易寫入；資格拒絕時不改變舊答案。活動結束及關閉課堂也使用 `BEGIN IMMEDIATE`，確保只有結束前受理的答案進入結果。相關介面與規則見 [活動 change 設計](openspec/changes/archive/2026-11-27-add-classroom-activity-phases/design.md)。

## 環境變數與機敏資料

程式只從環境變數讀取設定。啟動必須設定 `GUIDED_NOTES_SECRET_KEY` 和 `GUIDED_NOTES_DATABASE`；缺少時會指出變數名稱與設定方式。`GUIDED_NOTES_DEMO_CATALOG` 設為 `1` 才啟用示範清單。`.env.example` 僅供參考，不會自動載入，也不能放入真實值。

Google OAuth client 檔、Desktop token、Fernet key 與實際授權資料庫必須存放在 repo 外。帳密教師的 Notes 使用 `NOTES_GOOGLE_CLIENT_SECRETS` 與 `NOTES_GOOGLE_TOKEN`。Google 教師使用個別授權，啟動程式和瀏覽已保存的講義版本皆無須進行 Google 授權。

`.gitignore` 排除 `.env`、`*.sqlite3`、`instance/`、`.venv/`、憑證與 token 檔。請勿將實際密碼、secret key、OAuth 檔案或資料庫加入版本控制。

## Windows cmd：從空白資料庫開始

以下指令需在 repo 根目錄的 Windows cmd 執行。請安裝 Python 3.13，並使用全新的本機資料庫路徑。必要環境變數只對目前 cmd 視窗有效；開另一個視窗啟動伺服器時，需再次設定。

```bat
cd C:\path\to\se2026-group20-openspec
if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" (
  "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" -m venv .venv
) else (
  py -3.13 -m venv .venv
)
.venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -e .[dev]

set "GUIDED_NOTES_SECRET_KEY=replace-with-a-random-local-secret"
set "GUIDED_NOTES_DATABASE=instance\local.sqlite3"
set "GUIDED_NOTES_DEMO_CATALOG=1"

python -m flask --app guided_notes:create_app init-db
python -m flask --app guided_notes:create_app auth create-teacher teacher1
python -m flask --app guided_notes:create_app run
```

`create-teacher` 建立的是帳號密碼登入用的教師帳號，需先開啟帳密登入（在同一 cmd 視窗執行 `set "GUIDED_NOTES_PASSWORD_LOGIN=1"` 後再啟動）才能用此帳號登入；只用 Google 登入時可略過這一步。建立帳號時，命令會提示輸入兩次密碼，輸入不會顯示在畫面上。密碼不能放在命令參數中；兩次輸入不一致時不會建立帳號，請重新執行命令。成功啟動後，在瀏覽器開啟 `http://127.0.0.1:5000/`，選擇「教師登入」。

執行測試（同一 cmd 視窗、已啟用 `.venv`）：

```bat
python -m pytest
```

## 帳密教師的 Notes Desktop 授權與驗收

本機使用帳密教師驗收時，須以 `GUIDED_NOTES_PASSWORD_LOGIN=1` 啟用帳密登入。在同一個 cmd 視窗關閉示範清單，並確認兩個 OAuth 環境變數已指向 repo 外的不同檔案。以下路徑是占位範例，已有設定可以沿用。

```bat
set "GUIDED_NOTES_DEMO_CATALOG=0"
set "NOTES_GOOGLE_CLIENT_SECRETS=C:\private\google-client.json"
set "NOTES_GOOGLE_TOKEN=C:\private\google-token.json"
python -m flask --app guided_notes:create_app init-db
python -m flask --app guided_notes:create_app notes authorize-sheets
```

`init-db` 會補上 Notes 資料表並保留既有教師帳號。授權指令會開啟瀏覽器，請使用已列為測試使用者且能存取講義的 Google 帳號。授權成功後 token 會存到指定路徑。帳密教師收到 Desktop 重新授權提示時，再執行同一指令。

教師可從活動課程頁點選「匯入／管理講義」，進入 `/notes/courses/<course_id>` 匯入講義。若不經網頁、只想快速檢查講義能否辨識，也可從 `python -m flask --app guided_notes:create_app shell` 唯讀檢查一份測試講義。使用包含 `gid` 的分頁連結，下面的檢查會讀取該分頁並輸出題號與作答格數。

```python
from guided_notes.notes_format import parse_layout
from guided_notes.notes_sheets import GoogleSheets, source_from_link

spreadsheet_id, tab_id = source_from_link(input("測試講義分頁連結："))
sheets = GoogleSheets()
if tab_id is None:
    print(sheets.tabs(spreadsheet_id))
    tab_id = int(input("分頁 sheetId："))
questions = parse_layout(sheets.read(spreadsheet_id, tab_id))
print([(question["display_number"], len(question["items"])) for question in questions])
```

課程授權已接通，可直接從活動課程頁進入 `/notes/courses/<course_id>` 匯入講義。分別用單題範本副本和移動過表頭、欄位與題數的題組講義副本匯入、預覽及保存。活動結束後，教師課堂頁會顯示活動識別碼及該課程 Notes 入口；輸入活動識別碼後核對預覽，再確認回填。畫面顯示回讀確認後，在 Google Sheets 核對格位、答案、標號與格式。來源移動或內容變動時先檢查更新後的預覽，無法與固定版本配對時依提示重新匯入。

`pytest` 的 Sheets 與結算測試使用替身。`NOTES_COURSE_ACCESS` 由 activities 註冊；`NOTES_ENDED_SNAPSHOT` 由 `create_app` 註冊為 quiz 的 `get_ended_snapshot(teacher_id, activity_id)` adapter。真正的 Google Sheets 登入、讀寫與人工驗收須另外執行。

## 教師 Google 登入

教師可在登入頁按「使用 Google 登入」，以 Google 帳號登入。帳號密碼登入預設關閉，登入頁只顯示 Google 登入，與 SpecKit 組一致；本機測試或沒有 Google 設定時，可在啟動前設定 `set "GUIDED_NOTES_PASSWORD_LOGIN=1"` 開啟帳號密碼登入（只有值為 `1` 才開啟）。學生不需要 Google 帳號。

1. 在 Google Cloud Console 建立 OAuth 用戶端，類型選「Web application」，範圍只需 `openid`、`email`、`profile`。
2. 「已授權的重新導向 URI」加入以下兩個網址：
   - `http://127.0.0.1:5000/auth/google/callback`
   - `http://localhost:5000/auth/google/callback`
3. 下載 client JSON，放在 repo 外，並在啟動伺服器的 cmd 視窗設定路徑（以下為占位範例）：

```bat
set "GUIDED_NOTES_GOOGLE_WEB_CLIENT_SECRETS=C:\private\google-web-client.json"
python -m flask --app guided_notes:create_app init-db
python -m flask --app guided_notes:create_app run
```

既有資料庫須重新執行 `init-db`，以建立 Google 身分與登入嘗試資料表；既有資料不受影響。請以 `http://127.0.0.1:5000` 或 `http://localhost:5000` 開啟網站，兩者的登入狀態互不相通。未設定環境變數、檔案不存在、檔案位於 repo 內或使用其他網址時，Google 按鈕會停用並說明原因。

- 教師以 Google 驗證後的帳號識別（`sub`），不以 email 判斷；第一次登入會建立新教師，之後回到同一位教師。
- 由 Google 登入建立的教師不能用帳號密碼登入；`create-teacher` 不接受以 `google:` 開頭的帳號。
- 登出只登出本系統，不會登出 Google，也不影響同一瀏覽器的學生加入紀錄。
- Google 登入只建立教師身分。Google 教師在課程講義管理頁連接本人的 Sheets，帳密教師沿用上一節的 `NOTES_GOOGLE_*` Desktop 授權。
- `pytest` 以替身取代 Google 的 token 交換與 ID token 驗證，不連網、不需要真實憑證。

### Google 教師的講義匯入

1. 在教學或 Demo 環境先備份 SQLite，再依專案既有啟動方式執行 `flask --app guided_notes init-db`。這會新增 Notes 授權與流程資料表，保留既有紀錄。將 `GUIDED_NOTES_GOOGLE_TOKEN_KEY_FILE` 設為 repo 外的 Fernet key 檔。使用 `cryptography.fernet.Fernet.generate_key()` 產生並直接寫入私人檔案，限制檔案只供執行程式的帳號讀取，且將金鑰與資料庫分開備份。
2. 在既有 Web OAuth client 加入 `http://127.0.0.1:5000/notes/oauth/sheets/callback` 或 `http://localhost:5000/notes/oauth/sheets/callback`。保留原教師登入 callback。將驗收帳號加入 Google Cloud consent 的測試使用者，並啟用 Sheets API。
3. Google Picker 使用同一 Cloud project 的另一個 **Web application** client。設定 `GUIDED_NOTES_GOOGLE_PICKER_CLIENT_SECRETS`、`GUIDED_NOTES_PICKER_API_KEY`、`GUIDED_NOTES_PICKER_APP_ID`，其中 App ID 是該 project 的數字編號。開啟 Drive API 與 Google Picker API。Picker OAuth client 登記同一主機的 `/notes/oauth/picker/callback`，並登記使用的 JavaScript origin（`http://127.0.0.1:5000` 或 `http://localhost:5000`）。API key 依 Google Cloud 限制到實際使用的網站來源及 Google Picker API。整個授權流程使用同一個 origin。
4. 教師進入課程的「匯入／管理講義」，展開「＋匯入講義」。貼連結會在第一次讀取前提示連接本人的 Sheets；從 Google 雲端選擇會先取得獨立的選檔授權。選檔後在同課程選分頁、預覽並保存。Picker 未設定時，仍可使用個別 Sheets 授權貼連結。
5. 若 Google 拒絕授權或權限過期，使用原 Google 教師帳號重連，再重新預覽。回填仍須教師明確確認。若無法解密，先核對並恢復同一把私有 Fernet key，使用另一把 key 無法讀取已加密的憑證。停用 Picker 時，移除 Picker 配置即可保留本人 Sheets 貼連結路徑。若有代理伺服器，請停記或遮蔽兩個 Notes OAuth callback 的 query，停用 HTTP body／Authorization 等偵錯記錄，勿分享含憑證的開發者工具輸出。

Google Cloud 的實際窄 scope、選檔及真實 Sheets 權限驗收須使用測試帳號與試算表副本，並與替身測試分開記錄。

## 開發流程

每個功能使用獨立 OpenSpec change 與功能分支：`explore` → `propose` → `apply` → `verify` → `sync` → `archive`。完成 verify 後發 PR，由另一位組員審查；共同需求變動先與 SpecKit 組確認。
