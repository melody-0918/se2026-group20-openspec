# Tasks

> 基準：main `01b5928` 上 `.venv\Scripts\python.exe -m pytest -q` 為 310 passed（2026-11-29）。

## 1. 共用樣式基礎（app.css）

- [x] 1.1 在 `:root` 加入 `--space-1`～`--space-6` 間距尺度，保留 `font-size: 18px` 與藍色系，並把 `h1`～`h3`、`p`、`ul`、`form`、`label`、`fieldset`、`table` 的上下間距改用尺度（依 design Decision 2）。驗證：`tests/test_ui_styling.py` 通過；`grep -n "font-size: 18px" guided_notes/static/app.css` 有結果；`grep -nE "https?://|@import|url\(" guided_notes/static/app.css` 無外部來源。
- [x] 1.2 新增 `.card` 與 `main > section` 共用卡片樣式、卡片間一致間距、卡片內首尾子元素 margin 歸零，並加入 `[hidden] { display: none !important; }`；`main` 改為較輕外觀；清單規則改為 `main > ul > li` 與 `.card > ul > li` 共用。驗證：人工開啟學生頁「準備中」，講評牆、歷史、暫停提示不出現空卡片；開啟課堂頁確認在線人數與講評區已為卡片。
- [x] 1.3 重寫按鈕層級：主要（預設）、次要（`.button-link--secondary`、`.button--secondary`、`form[action$="/logout"] button`、`.writeback-preview-form button`、`#discussion-preview-button`、`#discussion-close`、`button[name="operation"]`、`#notes-picker-form + form button`）、危險（沿用 `form[action$="/close"] button`、`#notes-delete-confirm button`，加上 `a[href$="/delete"]` 刪除入口）；高度 44px、字重 600、無陰影；新增 `.button-row` 並與 `.button-link-group` 共用 flex 對齊規則，其內 `form`／`button`／`.button-link` margin 歸零。驗證：以 `grep -rn 'action=\|href=' guided_notes/templates` 確認每個選擇器只命中預期元素；人工檢查各頁按鈕層級正確、`Tab` 焦點框可見、停用按鈕為灰色。
- [x] 1.4 表單控制項與表格：輸入框與 `select` 最小高度 44px、左緣對齊；`input[type="checkbox"]` 恢復原尺寸；`.discussion-candidate` 改為 flex 單行；`#discussion-candidates > br` 隱藏；`fieldset`／`legend` 外觀；`#discussion p > label` 堆疊對齊；表格儲存格內距改用尺度；徽章（`#classroom-status`、`#activity-phase`、`.winner-label`）框線變細但保留文字。驗證：人工在課堂頁挑選匿名講評勾選答案，勾選框與文字同一行、`select` 左緣對齊。（講義回填預覽表格欄位對齊已併入 3.3。）
- [x] 1.5 `@media (max-width: 640px)` 調整卡片內距、輸入框全寬、按鈕列換行、表格在卡片內水平捲動；新增 `@media print`（無陰影、深灰框線、`break-inside: avoid`）。驗證：人工以 375px 寬度開啟課堂頁與講義頁，頁面無橫向捲軸、按鈕換行可點；瀏覽器列印預覽選黑白，卡片框線與狀態文字可辨識。

## 2. 模板外層包裝（只加標籤與 class，不改文字、id、name、action、腳本）

- [x] 2.1 `login.html`：在 `{% if password_login_enabled %}` 內以 `<section class="card">` 包住帳密表單，`<section aria-label="Google 登入">` 不改。驗證：`.venv\Scripts\python.exe -m pytest tests/test_password_login_toggle.py tests/test_google_login.py -q` 通過。
- [x] 2.2 `activities_courses.html`：建立課程表單與課程列表合併為一個 `<section class="card">`（表單在上、列表在下）；`activities_course.html`：依 design Decision 5 包兩個 `<section class="card">`。驗證：`.venv\Scripts\python.exe -m pytest tests/test_activities.py -q` 通過；人工在課程頁加入清單（確認 `<script>` 仍補上 `import_id`／`import_version`，加入成功）並建立課堂。
- [x] 2.3 `activities_classroom.html`：已加入組別、活動、建立活動（含提示與建立表單）各包 `<section class="card">`，並把 `<section id="classroom-presence" …>…</section>` 整段原封不動移入已加入組別卡片的 `</ul>` 之後（在線人數清單項目外觀與已加入組別相同、第二個 `h2` 上方間距一致、`#presence-stale` 顯示正常）；移除三處 `style="display:inline"`，開始／結束表單外包 `<div class="button-row">`（在原 `{% if classroom.status == 'open' %}` 內）；「關閉課堂」表單移出建立活動卡片，與「回課程」連結放進頁尾 `<div class="button-row">`（關閉課堂與回課程並排，沿用 `.button-row` 一般間距），關閉課堂仍只在 `classroom.status == 'open'` 時出現，表單內容逐字不變。驗證：`grep -n 'style=' guided_notes/templates/activities_classroom.html` 無 `display:inline`；`git diff` 確認關閉課堂表單逐字未變、建立活動卡片的 `{% if %}`／`</section>` 配對正確；`.venv\Scripts\python.exe -m pytest tests/test_classroom_rules.py tests/test_discussion_wall.py tests/test_notes_deletion.py -q` 通過；人工按開始、結束、關閉課堂（確認對話框仍出現）行為與修改前相同（「預覽回填講義」行為已併入 3.3）；課堂結束後頁尾只剩「回課程」；學生加入後在線人數約 1 秒內更新，停止伺服器後出現「資料可能已過期」；關閉課堂與回課程並排、間距一致，窄螢幕可正常換行。
- [x] 2.4 `notes.html`：匯入、已保存版本、結算後回填各包 `<section class="card">`；`<details id="notes-import-menu"`、`#notes-delete-confirm` 與各按鈕標記不變。驗證：`.venv\Scripts\python.exe -m pytest tests/test_notes.py tests/test_notes_picker.py tests/test_notes_deletion.py -q` 通過。
- [x] 2.5 比對差異確認只新增包裝標籤與 class、只移除 `display:inline`：`git diff --word-diff guided_notes/templates` 中沒有任何文字、`id`、`name`、`action`、`href` 或 `<script>` 內容的變更；`git diff --stat` 不含 `README.md`、`openspec/config.yaml` 或任何 `.py`／`.js` 檔。

## 3. 整合驗證

- [x] 3.1 執行完整 `.venv\Scripts\python.exe -m pytest -q`，結果與基準 310 passed 一致；執行 `openspec validate refresh-layout-tidy --strict` 通過。
- [x] 3.2 人工驗收（桌面寬度與 640px 以下各一次）。每頁確認：區塊為卡片、間距一致、按鈕對齊、狀態有文字、窄螢幕可用。
  - 教師：首頁、登入頁、課程清單、課程頁、課堂頁（有已結束活動且有講評公開中）、講義管理頁（含刪除確認；回填預覽表格已併入 3.3）。
  - 學生：加入頁、準備中、搶答中、已結束、講評中、課堂已結束（含伺服器渲染與輪詢中被關課兩種情況）。
- [ ] 3.3 以兩份不同版面的 Guided Notes（「單題」與「題組＋單題」範本）各走一次匯入預覽與結算後回填預覽，確認講義頁的卡片、表格與按鈕在兩種題型下皆對齊，且回填流程行為與修改前相同。註：真實 Guided Notes 的匯入預覽與回填預覽只有組員 A 的電腦有 Google Sheets 授權，由組員 A 在 Demo 排練時執行，結果記錄在 PR 中（於 PR 中追蹤）；示範模式無法執行回填預覽。另併入以下需真實 Sheets 的項目（需真實 Sheets，由組員 A 在 Demo 排練時執行，於 PR 中追蹤）：1.4 講義回填預覽表格欄位對齊；2.3 課堂頁「預覽回填講義」行為；3.2 講義管理頁回填預覽表格（含 640px 以下在卡片內水平捲動）。

## Workflow follow-up

- 依本組慣例依序完成：apply → 人工驗收（3.2、3.3）→ verify → sync → archive。
- 上述全部完成後，才由組員自行 commit、push 並發 PR；AI 代理不 commit、不 push。

## Apply Notes

- 2026-11-29（台北時間）apply 完成自動化部分。完整 pytest：310 passed（與基準相同）；`openspec validate refresh-layout-tidy --strict` 通過。
- 已勾選的只有驗證方式完全為自動檢查的 1.1、2.1、2.4、2.5、3.1。
- 1.2～1.5、2.2、2.3 的程式修改與自動化檢查已完成（pytest 通過、選擇器命中已以 grep 核對、模板只新增包裝標籤並移除三處 `display:inline`），但這些 task 含人工檢查，留待人工驗收後再勾選。
- 3.2、3.3 為人工驗收，未執行。

## Manual Acceptance Notes

2026-11-29（台北時間），示範模式，組員執行人工驗收，結果如下：

1. 開始／結束並排可按，行為與修改前相同：通過
2. 學生加入並送出答案，畫面為卡片：通過
3. 挑選匿名講評：勾選框與文字同一行，學生畫面出現答案 A／B：通過
4. 375px 寬度無橫向捲軸、按鈕換行：通過
5. 頁尾「關閉課堂」與「回課程」並排，按下出現確認視窗，確認後學生端顯示「課堂已結束」；關課後頁尾只剩「回課程」：通過
6. 課程清單為一張卡片；課堂頁在線人數併入已加入組別，約每秒更新：通過

佐證：組員以沙盒自動化流程在桌面與手機寬度拍下教師與學生各階段截圖，作為各 task 人工檢查的佐證。

依上述結果勾選 1.2、2.2。第一輪結果未涵蓋、截圖也無法證明的項目，以第二輪處理如下。

### 第二輪：A 類補驗（示範模式）

- 1.3：在課堂頁按 Tab，焦點框清楚可見：通過
- 1.5：列印預覽選黑白，卡片框線與狀態文字（進行中、已結束、勝組）可辨識：通過
- 2.3：停止伺服器後，課堂頁在線人數下方出現「資料可能已過期」：通過

### B 類：併入 3.3（需真實 Sheets，由組員 A 在 Demo 排練時執行，於 PR 中追蹤）

- 1.4 的講義回填預覽表格欄位對齊。
- 2.3 的課堂頁「預覽回填講義」行為。
- 3.2 的講義管理頁回填預覽表格。

B 類項目已從 1.4、2.3、3.2 移到 3.3。這三項其餘的人工步驟都已由第一輪結果 1～6、截圖與第二輪 A 類結果涵蓋，因此連同 1.3、1.5 一併勾選。3.3 維持未勾選。
