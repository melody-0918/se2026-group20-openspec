# Design

## Context

See [proposal.md](proposal.md) for motivation and scope, and [specs/activities/spec.md](specs/activities/spec.md) for externally visible behavior. 現有 `activities` 以 `guided_notes_join_proof` cookie 授權學生，`student_state_api` 提供學生課堂狀態；教師課堂頁另以 `state_version` 輪詢並在版本變更時重新載入。`state_version` 代表課堂／活動狀態，不適合承載每秒變動的在線狀態。Quiz 提交會在 SQLite `BEGIN IMMEDIATE` 交易內檢查資格並寫入答案，因此在線心跳不得取得長交易鎖。

## Goals / Non-Goals

**Goals:**

- 以加入證明作瀏覽器身分，以分頁識別區分同瀏覽器的分頁 lease，教師彙總時每份證明最多計一人。
- 使用伺服器時間判斷 4 秒心跳期限；pagehide 離開標記保存 120 秒，防止舊心跳復活。
- 將在線讀取與活動版本輪詢分離，心跳／離開回報不修改活動或 quiz 資料。
- 讓既有資料庫可由重跑 `init-db` 安全增加新表；清理限於過期分頁紀錄與離開標記。

**Non-Goals:**

- 改變 quiz 提交交易、答案或順位；修改 Guided Notes；提供學生在線狀態畫面。
- 以伺服器推播取代既有約 1 秒輪詢。
- 以寬限時間消除瀏覽器背景分頁計時器降頻／凍結造成的短暫離線；此為人工實測的已知限制。

## Decisions

### 儲存模型與生命週期

新增 SQLite 表 `classroom_presence_pages`，每列代表一個加入證明下的一個頁面分頁：

- `proof_id` 外鍵指向 `student_proofs.id`；
- `page_id` 為頁面產生的隨機識別；
- `last_seen_at` 為伺服器記錄的最近心跳時間，以毫秒或浮點秒精度儲存；
- `departed_until` 可空，以毫秒或浮點秒精度儲存，收到 pagehide 後設成伺服器現在時間加 120 秒。
- `(proof_id, page_id)` 為唯一鍵，另為課堂／證明彙總查詢建立必要索引（可透過 proof 關聯取得課堂與組別）。

SQLite 是跨執行緒與多程序共用的權威來源，重啟後由時間戳自然判斷過期；記憶體方案會造成程序間計數不一致且重啟清空。每個心跳只做一個短 SQL 寫入，不呼叫 `immediate_transaction`，不在心跳持有寫鎖期間執行其他工作。離開標記以同一資料列保存；有未到期標記時，心跳更新條件不成立，不能清除或覆寫它。重複離開通知具冪等性，保留標記的到期時間至少為收到通知後 120 秒。

在線定義為課堂仍開放、分頁最近一次伺服器心跳距今不超過 4 秒，且無尚未到期的離開標記。時間以伺服器端可替換的 `now` 函式取得，所有寫入與期限比較共用該時鐘；測試可替換此函式推進時間，不使用真實 sleep。按 `(classroom_id, team_id)` 對符合條件的 `proof_id` 去重計數，再以課堂所有 `teams` 左連接彙總，故 0 人組也會回傳。關課後讀取端不計算在線人數；心跳與離開端點一律拒絕已關閉課堂。

初始化在既有 `SCHEMA` 使用 `CREATE TABLE IF NOT EXISTS` 與 `CREATE INDEX IF NOT EXISTS`，不改既有資料表或 schema 版本，不觸碰組別、proof、quiz submissions/answers。只在教師在線 API 讀取時執行一條帶有課堂條件的 `DELETE`：移除該課堂中已逾期的離開標記／分頁列，以及心跳逾時且超過 120 秒保留時間的分頁列。離開標記與分頁列同列，因此清理不會刪除任何身份或作答資料。心跳維持單一簡短寫入，不做清理。重跑初始化不影響既有資料；不新增背景執行緒或排程。

### 識別與請求安全

學生頁每次載入產生新的隨機 page ID，只存在 JS 記憶體，不寫入 `sessionStorage`。`pageshow` 若 `event.persisted` 為 true（BFCache 恢復），先換新 page ID 再恢復心跳。伺服器驗證識別僅含允許字元且長度固定在規格化範圍，拒絕空值、超長與格式錯誤。

端點採課堂路徑帶入 `classroom_id`、表單欄位 `page_id` 與 `csrf_token`，不得接受 `team_id`、組名或其他組別輸入。服務端先以既有 proof cookie 查出 proof、實際課堂與組別，再核對課堂路徑相符、proof 未撤銷、課堂開放；所有不符情況拒絕且不寫在線資料。錯誤沿用既有 AppError JSON 格式：無效／不符加入證明回 `STUDENT_PROOF_INVALID`（401），其他課堂視為不可存取資源回 `RESOURCE_NOT_FOUND`（404），已關課回 `CLASSROOM_CLOSED`（409），CSRF 不符回 400。教師 API 先以登入教師身分及 `_owned_classroom` 驗證課堂所有權；非該課堂教師不回傳資料。

`sendBeacon` 無法設定自訂 header，因此 heartbeat、leave 的 `csrf_token` 使用表單欄位。pagehide 優先用 `navigator.sendBeacon`；不支援時用 `fetch(..., { keepalive: true })`。只在 `pagehide` 標記離開；`visibilitychange` 不做離開操作。瀏覽器 `online` 事件立即觸發額外心跳。

### 端點與前端隔離

在 `activities` Blueprint 提供三個端點，命名與路由可依現有慣例調整，但輸入輸出契約固定：

| 操作 | 輸入 | 輸出／錯誤 |
|---|---|---|
| 學生 heartbeat | `classroom_id` 路徑、表單 `page_id`、`csrf_token`、proof cookie | 成功回簡短 `{ok: true}`；無效 proof 401、路徑課堂不符 404、關課 409、CSRF／page ID 格式錯誤 400 |
| 學生 leave | 同 heartbeat；Beacon 支援的表單編碼 | 成功回簡短 `{ok: true}`；拒絕條件同 heartbeat |
| 教師在線讀取 | `classroom_id` 路徑、教師登入 session | JSON 課堂識別及組別 `{team_id, team_name, online_count}` 清單（含 0）；未登入 401、非擁有者 404 |

心跳排程與 `refresh()` 完全分離，使用自己的 interval 與 request identity／進行中狀態，不讀寫活動輪詢的 `pollInFlight`、`nextRequestSequence` 或 `appliedRequestSequence`。每次送出使用單調遞增的 heartbeat request identity；只有仍為目前 identity 的請求完成時才能清除其進行中狀態，確保舊請求不能清掉較新的標記。心跳失敗不顯示錯誤，下次排程或 `online` 事件正常重試。

教師課堂頁新增一個獨立在線人數區塊與約每秒輪詢，不與 state API 或 quiz 結果輪詢共用序號。每次在線請求附遞增序號；只有序號高於最後套用值的回應能更新區塊。非成功回應、JSON 錯誤或網路錯誤保留最後成功數字並顯示「資料可能已過期」；成功回應更新所有組別並清除此提示。由 state_version 造成整頁重新載入時，初始 HTML 以伺服器取得的最新在線數呈現，JS 載入後立即呼叫在線 API，再進入輪詢，避免區塊等待一個完整週期。

### 與其他模組的介面

所有實作位於 `activities` Blueprint／DB 層，不新增 notes 或 quiz 呼叫。`guided_notes.security.validate_request_token()` 已支援表單欄位 CSRF，Beacon 以 `application/x-www-form-urlencoded` 或 `FormData` 提供該欄位。quiz 仍自行管理其 `BEGIN IMMEDIATE` 交易；presence heartbeat 不呼叫 `immediate_transaction`、不更新 `state_version`，且其 SQL statement 在返回前完成，不包住 quiz 作業。

### 隱私與機敏資料

不記錄個人名稱；資料僅含既有 proof 關聯、隨機分頁識別及伺服器時間。加入證明原始 token 不寫入新表，沿用既有雜湊 proof 查詢。無新增 OAuth、密碼或 secret 設定，既有機敏設定管理方式不變。

## Risks / Trade-offs

- [背景頁計時器降頻或凍結會超過 4 秒未心跳] → 保持明確 4 秒門檻，不延長；以人工驗收記錄瀏覽器、前景／背景時長及觀察到的離線／恢復時間。
- [SQLite 高頻寫入可能與 quiz 寫入競爭] → 每個心跳單一短寫入、避免顯式長交易；清理只在教師讀取時用單一課堂限定 DELETE。自動測試驗證 heartbeat 不改 state_version 且不改 quiz 結果。
- [pagehide 與另一分頁心跳同時抵達] → 每頁使用獨立 page ID 與列級離開標記；彙總按 proof 去重，只將離開標記套用到對應分頁。
- [BFCache 恢復後舊頁面請求晚到] → 恢復時產生全新 page ID，舊 page ID 的離開標記不能阻止新分頁 lease。
- [按秒輪詢造成讀取負載] → 教師 API 只讀取單一課堂彙總，並由資料庫索引支援；不觸發整頁重載。

## Migration Plan

1. 以可重複執行的 `init-db` 增加 presence page 表及索引，不修改既有列與 schema version；時間戳採毫秒或浮點秒精度。
2. 部署端點與頁面；既有加入 proof 自動作為 presence 身分，不需轉換舊資料。
3. 回退程式時可停止使用新表；不需刪除資料表。若清理新表，只可清理該表的過期列，不刪既有核心資料。

自動測試使用既有 pytest 與 Flask test client。頁面 JS 以回應 HTML／內嵌 script 的結構斷言檢查，不新增 Node、Playwright 或其他套件；瀏覽器實際行為由 tasks.md 第 4 節人工檢查。伺服器時間來源可替換，使 4 秒逾時與 120 秒離開標記能以固定時間測試。

## Open Questions

無。
