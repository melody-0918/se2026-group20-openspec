# Design

## Context

動機見 proposal.md 的 Why。現況：

- 全部 10 份模板都載入 `guided_notes/static/app.css`（316 行）；`main` 是唯一的白色外框，內部的 `h2` 區塊沒有分隔，只有 `main > ul > li` 被畫成小框。
- 按鈕統一為 `min-height: 52px`、字重 700、藍底；危險樣式以 `form[action$="/close"] button` 與 `#notes-delete-confirm button` 選擇器套用。
- `activities_classroom.html` 有三處 `style="display:inline"`：活動的「開始」「結束」兩個表單，以及 `.button-link-group` 內的 `.writeback-preview-form`。
- 學生頁「課堂已結束」狀態由 `showClassroomEnded()` 以 JS 直接重建 `main` 的子元素（`h1`、`p#classroom-ended`、連結段落），伺服器渲染的關課頁也是同樣結構。本次不得改 JS。
- 既有測試會比對部分完整標記字串，修改模板時這些字串必須逐字保留（見 Decisions 5）。
- 基準：main（`01b5928`）上 `.venv\Scripts\python.exe -m pytest` 為 **310 passed**。

## Goals / Non-Goals

**Goals:**

- 以 CSS 自訂屬性定義一組間距尺度與按鈕層級，各頁共用。
- 區塊卡片化，必要時只新增外層包裝元素或 class。
- 移除不必要的行內樣式。

**Non-Goals:**

- 不重新設計版面（不加側欄、導覽列、圖示）；不做深色模式。
- 不改任何文字、id、`name`、`action`、腳本、Python；不新增套件或外部資源。
- 不為外觀新增自動測試的像素比對；以既有測試＋人工驗收為準。

## Decisions

### 1. 版面骨架：`main` 為頁面底板，區塊為內層卡片

- `main` 保留為白色頁面底板，但改為較輕的外觀（1px 邊框、移除大陰影，內距略縮）。
- 功能區塊以 `.card` 呈現：1px `#d6dee8` 邊框、圓角 10px、白底、無陰影、內距 `--space-5`。卡片之間以 `--space-5` 間距排列。
- 既有的 `main > section`（如 `#discussion`、學生頁 `#activity`、`#history`、`#discussion-wall`、登入頁 Google 區、講義刪除確認）以 CSS 選擇器直接套用相同卡片樣式，不需改模板。
- 只有一個區塊的頁面（首頁、錯誤頁、教師首頁、加入頁、課堂已結束）不再包卡片，`main` 本身即為卡片。

**為何不讓 `main` 透明、每頁全部包卡片**：課堂已結束狀態由 JS 重建 `main` 子元素，不能加卡片包裝；若 `main` 透明，該狀態的內容會直接落在灰色背景上，與伺服器渲染頁不一致。也考慮過以 `:has()` 做後援，但多一個瀏覽器相容風險，今晚截止不值得。

### 2. 間距尺度

在 `:root` 定義 `--space-1: 0.25rem`、`--space-2: 0.5rem`、`--space-3: 0.75rem`、`--space-4: 1rem`、`--space-5: 1.5rem`、`--space-6: 2rem`，所有 margin / padding / gap 改用這組值：

| 元素 | 上 / 下間距 |
| --- | --- |
| `h1` | 0 / `--space-5` |
| `h2` | `--space-6` / `--space-3`；卡片內第一個子元素上緣歸零 |
| `h3` | `--space-5` / `--space-2` |
| `p`、`ul`、`form`、`fieldset`、`table` | `--space-3` / `--space-3` |
| `label`（區塊） | `--space-3` / `--space-3`；控制項與標籤文字間 `--space-1` |
| 卡片內最後一個子元素 | 下緣歸零 |

保留 `:root { font-size: 18px; }`（`tests/test_ui_styling.py` 檢查）。

### 3. 按鈕層級

| 層級 | 外觀 | 套用對象 |
| --- | --- | --- |
| 主要 | 藍底 `#0759a5` 白字 | 預設 `button` 與 `.button-link` |
| 次要 | 白底、藍框、藍字 | `.button-link--secondary`、新增的 `.button--secondary` class，以及以既有選擇器指定的按鈕：登出表單按鈕、`.writeback-preview-form button`、`#discussion-preview-button`、`#discussion-close`、`button[name="operation"]`（更改分頁／取消並返回）、「重新授權選檔」 |
| 危險 | 白底、紅框 `#a61b1b`、深紅字 | 沿用 `form[action$="/close"] button`、`#notes-delete-confirm button`；「刪除整份講義」入口連結改為紅框外觀，文字不變 |

- 降低視覺重量：`min-height` 52px → 44px（仍符合可點擊範圍），內距 `0.5rem 1rem`，字重 700 → 600，圓角 8px，無陰影；停用狀態維持灰底並有 `cursor: not-allowed`。
- 次要按鈕優先用 CSS 選擇器指定，因為多數按鈕的標記被測試逐字比對（如 `<button>預覽回填講義</button></form>`、`<button>確認回填</button>`），加 class 會讓測試失敗。實作時須先確認各選擇器只命中預期按鈕（例如登出表單的 `action` 結尾、刪除入口的 `href` 片段）。
- 對齊：新增 `.button-row`（`display:flex; flex-wrap:wrap; align-items:center; gap: var(--space-2) var(--space-3)`），與既有 `.button-link-group` 共用規則；兩者內的 `form`、`button`、`.button-link` margin 歸零，使同列高度一致、間距相同。
- 狀態徽章 `#classroom-status`、`#activity-phase`、`.winner-label` 保留文字，只把框線改細、字重降一級。

### 4. 表單控制項與表格

- 文字輸入與 `select` 維持區塊顯示、`width: min(100%, 560px)`、`min-height` 改 44px，與按鈕等高，左緣對齊卡片內距。
- **勾選框修正**：目前 `input:not([type="hidden"])` 會讓 checkbox 也變成 560px 寬、52px 高的區塊。新增 `input[type="checkbox"]` 覆寫為原尺寸；`.discussion-candidate` 改為 `display:flex; align-items:center; gap: var(--space-2)`，並以 CSS 隱藏其後由 JS 插入的 `<br>`（`#discussion-candidates > br { display:none }`），不改 JS。
- `fieldset`：1px 邊框、圓角 8px、內距 `--space-4`，`legend` 字重 600；`#create-activity-fields` 停用時保持原 `disabled` 行為，只改外觀。
- 講評區的兩個 `select` 標籤目前同在一個 `<p>` 內，以 CSS 讓 `#discussion p > label` 依序堆疊對齊即可。
- 表格：維持 `border-collapse`，儲存格內距 `--space-2 --space-3`；640px 以下沿用 `display:block; overflow-x:auto`，表格在卡片內捲動。

### 5. 各頁分組：只改 CSS 或需改模板

| 頁面（模板） | 區塊 | 處理方式 | 原因 |
| --- | --- | --- | --- |
| 首頁 `index.html` | 單一區塊 | 只改 CSS | `main` 即卡片 |
| 登入 `login.html` | 帳密表單、Google 登入 | **改模板**：在 `{% if password_login_enabled %}` 內以 `<section class="card">` 包住帳密表單 | Google 區已是 `main > section`；帳密表單沒有容器。`<section aria-label="Google 登入">` 被測試逐字比對，不可加 class |
| 錯誤頁 `error.html` | 單一區塊 | 只改 CSS | — |
| 教師首頁 `teacher.html` | 單一區塊 | 只改 CSS | 登出按鈕以選擇器改為次要 |
| 課程清單 `activities_courses.html` | 建立課程＋課程列表 | **改模板**：一個 `<section class="card">`，建立課程表單在上、課程列表在下 | 表單與 `ul` 是 `main` 直接子元素，無法用 CSS 分組；兩者內容少，合為一張卡片較精簡 |
| 課程頁 `activities_course.html` | 題目清單（清單＋匯入入口＋加入表單）、課堂（清單＋建立表單） | **改模板**：兩個 `<section class="card">`，各以原 `h2` 開頭 | 同上；`<script>` 以 `form[action$="/catalogs"]` 選取，包裝不影響 |
| 課堂頁 `activities_classroom.html` | 已加入組別（含各組在線人數）、活動、挑選匿名講評、建立活動、頁尾操作 | **改模板**：已加入組別、活動、建立活動（含提示與建立表單）各包一個 `<section class="card">`；`<section id="classroom-presence" …>…</section>` 整段原封不動移入已加入組別卡片的 `</ul>` 之後（見下方「在線人數併入已加入組別」）；開始／結束表單外包 `<div class="button-row">`；「關閉課堂」表單移出建立活動卡片，與「回課程」連結一起放進頁尾 `<div class="button-row">`（見下方「課堂頁頁尾」） | 講評 `#discussion` 已是 `main > section`，只改 CSS；在線人數與已加入組別內容相關，併為一張卡片；其餘是裸 `h2`＋內容 |
| 講義管理 `notes.html` | 刪除確認、匯入、已保存版本、結算後回填 | **改模板**：匯入（`h2` 到取消／重設表單）、已保存版本、結算後回填各包一個 `<section class="card">` | 刪除確認已是 `main > section`；其餘為裸 `h2`。`<details id="notes-import-menu"` 開頭標籤不變 |
| 加入頁 `activities_join.html` | 單一表單 | 只改 CSS | — |
| 學生頁 `activities_student.html` | 課堂／組別資訊、講評、活動、歷史 | 只改 CSS | 講評、活動、歷史已是 `main > section`；`<section id="history" hidden><h2>本堂歷史結果</h2>` 被測試逐字比對，不改。課堂已結束狀態維持 `main` 單卡（見 Decision 1） |

列表樣式：原本 `main > ul > li` 的小框在包進卡片後不再命中，改為 `.card > ul > li` 與 `main > ul > li` 共用規則（1px 邊框、`--space-3` 內距、項目間 `--space-2`）。課堂頁每個活動 `li` 內的結果區與按鈕列依同一尺度排列。

**包裝時逐字保留的標記**（測試比對）：`<fieldset id="create-activity-fields" >` / `disabled>`、`<p id="create-activity-hint" role="status">…</p>`、`.writeback-preview-form` 表單內的 hidden input 與 `<button>預覽回填講義</button></form>`、`<p id="classroom-ended">課堂已結束</p>`、`<a id="join-another-classroom" class="button-link button-link--secondary" …`、`<section aria-label="Google 登入">`、`<button type="submit">使用 Google 登入</button>`、`<button>確認回填</button>` / `<button disabled>確認回填</button>`、`<details id="notes-import-menu"`、`<h2>答案講評</h2>`。包裝只在這些元素外層加標籤，不改其屬性。

**在線人數併入已加入組別**：`#classroom-presence` 的開頭標籤與屬性（`aria-live`、`data-url`）、內部 `h2`、`#presence-list`、`#presence-stale` 逐字不變，只移到已加入組別卡片內。它不再是 `main > section`，因此沒有自己的外框（預期）。CSS 補強：`#presence-list` 加入清單列選擇器，項目外觀與已加入組別相同；`.card > section` 上方間距 `--space-5`（與卡片間距相同），其第一個子元素（第二個 `h2`）上緣歸零；`#presence-list` 下緣歸零、`#presence-stale` 上緣 `--space-3`，使提示平常隱藏時卡片底部不留空，顯示時仍維持原 `role="status"` 外觀。輪詢腳本以 id 取得這三個元素，搬移位置不影響。

**課堂頁頁尾**：原本「關閉課堂」位於建立活動卡片底部，與建立活動混在一起，容易誤按。改為頁尾一列：`<div class="button-row">` 內先放「回課程」連結（次要），再放 `{% if classroom.status == 'open' %}` 包住的關閉課堂表單（危險）。表單的 `action`、csrf、`onsubmit` 的 `confirm`、按鈕文字逐字不變。關閉課堂與回課程並排，沿用 `.button-row` 的一般間距，不另加對齊規則；窄螢幕時依 `.button-row` 一般規則換行。課堂結束後這一列只剩「回課程」。原本包住「回課程」的 `<p>` 改為這個 `div`，沒有測試比對該 `<p>`。

### 6. `style="display:inline"` 評估

| 位置 | 是否移除 | 理由 |
| --- | --- | --- |
| `.writeback-preview-form`（活動結果操作列內） | **移除** | 父層 `.button-link-group` 是 flex 容器，子元素一律被區塊化，`display:inline` 本來就無效果。測試正則 `action="([^"]+)"[^>]*>` 不依賴此屬性。改以 `.button-link-group > form { margin: 0 }` 處理全域 `form` margin |
| 活動「開始」「結束」表單 | **移除**，改包 `<div class="button-row">` | 行內顯示只是讓兩個按鈕同列；改由 flex 列處理，並達成同列對齊。沒有 JS 以樣式或位置選取這兩個表單（課堂頁腳本只選 `form[action$="/activities"]`）；測試以 `action=".../end".*?</form>` 正則擷取，不受影響。`button-row` 放在 `{% if classroom.status == 'open' %}` 之內，顯示條件不變 |

### 7. 其他

- `[hidden] { display: none !important; }`：卡片規則會設定 `display`，可能蓋過瀏覽器對 `hidden` 屬性的預設，導致隱藏區塊（講評牆、歷史、暫停提示、`#presence-stale`）露出空卡片。此規則確保 JS 以 `hidden` 控制的顯示條件不變。
- `@media print`：移除陰影與背景色，卡片框線改深灰，`break-inside: avoid`，確保黑白列印時區塊仍以框線分隔。
- `@media (max-width: 640px)`：卡片內距縮為 `--space-4`，按鈕列換行，輸入框寬 100%。

### 模組介面與機敏設定

- 與其他模組的介面（notes、activities、quiz、discussion 的路由、輸入欄位、輸出 JSON、錯誤代碼）**全部不變**；本次只改樣式與模板外層結構，沒有新增或修改錯誤代碼。
- 不涉及 Guided Notes 的辨識與回填邏輯；題號、題組、填空格辨識及「不覆蓋小題標號」的既有設計不受影響。
- 不涉及任何機敏設定：OAuth client 檔、token、教師密碼與 secret key 仍依既有設計以 repo 外檔案與環境變數提供，本次不讀取也不新增。

## Risks / Trade-offs

- [包裝元素讓測試的逐字比對失敗] → 只在受保護的元素外層加標籤；每改一份模板就跑對應測試檔，最後跑完整 pytest 並與 310 passed 基準比對。
- [卡片 `display` 蓋過 `hidden`，隱藏區塊露出] → 加入 `[hidden]` 全域規則；人工驗收學生頁各階段時檢查沒有空卡片。
- [CSS 選擇器誤命中其他按鈕（例如 `[action$="/close"]`）] → 實作時逐一以 `grep` 確認 `action`／`href` 結尾；講評的「關閉講評」是無 form 的 JS 按鈕，不會被 `form[action$="/close"]` 命中，另以 id 設為次要。
- [降低按鈕高度影響觸控] → 維持 44px 最小高度；窄螢幕人工檢查可點擊範圍。
- [卡片內再有清單小框，視覺層級過多] → 清單項目只用細框與淺底，不加陰影；活動項目內的結果框維持左側色條加文字。
- [課堂已結束頁無卡片分組] → 該頁只有一個區塊，`main` 本身即卡片，可接受。

## Migration Plan

純前端樣式變更，無資料遷移。回復方式：還原 `guided_notes/static/app.css` 與本次修改的模板即可。
