# Design

## Context

- 狀態同步現況
  - 教師課堂頁每秒輪詢 `/activities/api/classrooms/<id>/state`，`state_version` 變大就整頁 reload。
  - 學生頁每秒同時輪詢 `/quiz/api/student/state` 與 `/activities/api/student/state`。只有 `state_version` 改變時，才重抓 `/quiz/api/student/history`（`refreshHistory(appliedVersion)`）。
- 寫入串行化：所有狀態轉換都用 `activities.immediate_transaction`（`BEGIN IMMEDIATE`）。`create_activity` 會在鎖內重新檢查前提。
- 現有模組依賴：`quiz` 匯入 `activities`，`activities` 不匯入 `quiz`。
- 題目文字：正式模式由 `notes.get_course_catalog` 提供 `question_text`、`item_text`；示範目錄（`DEMO_CATALOG`）沒有這兩個欄位。
- 不可修改的檔案：`notes*.py`、`results_csv.py`、`google_login.py`、`auth.py`、`config.py`、`login.html`。

動機見 proposal.md「Why」；行為契約見 `specs/`。

## Goals / Non-Goals

**Goals:**
- 教師發布或關閉講評時，自己的頁面不重整，勾選不消失。學生頁 5 秒內同步。
- 具名結果的暫停在伺服器端完成，任何學生回應都不會同時帶有「講評中」與具名資料。
- 講評的開啟與課堂流程（建立活動、開始活動、關課）在同一把寫入鎖內串行化。
- 預覽內容與學生實際看到的內容完全相同。

**Non-Goals:**
- 不即時推播（沿用輪詢）。
- 不讓教師的其他分頁自動得知講評已更新，只在送出時以 `DISCUSSION_STALE` 拒絕。
- 不改變 `state_version` 的既有語意與遞增時機。

## Decisions

### D1 獨立、單調遞增的講評版本號（本組自行決定）

- 每間課堂在 `classroom_discussions` 有一列，含 `version`（尚無資料時視為 0）。
- 發布、關閉，以及自動撤牆（僅限原本是開啟狀態）都會讓 `version + 1`。這些操作都不遞增 `state_version`。
- 替代方案：發布時遞增 `state_version`。
  - 好處：學生頁現有的重抓歷史邏輯可以直接沿用。
  - 不採用的原因：教師頁會被重整，勾選與預覽中斷；而且 `ended_seq` 取自 `state_version`，混入講評事件會讓語意變得模糊。
- 自動撤牆時，如果講評本來就是關閉狀態，不遞增版本，以免讓沒有實質變更的舊分頁收到 `DISCUSSION_STALE`。

### D2 資料表（`db.py` SCHEMA，`CREATE TABLE IF NOT EXISTS`）

```
classroom_discussions(
  classroom_id TEXT PRIMARY KEY REFERENCES classrooms(id),
  version      INTEGER NOT NULL DEFAULT 0 CHECK (version >= 0),
  status       TEXT NOT NULL DEFAULT 'closed' CHECK (status IN ('open','closed')),
  activity_id  TEXT REFERENCES activities(id),
  question_id  TEXT,
  payload_json TEXT,          -- 學生看到的內容（唯一來源）
  published_at TEXT, closed_at TEXT)

classroom_discussion_cards(  -- 只給教師用：標記 -> submission
  classroom_id  TEXT NOT NULL REFERENCES classrooms(id),
  position      INTEGER NOT NULL,
  label         TEXT NOT NULL,
  submission_pk INTEGER NOT NULL REFERENCES quiz_submissions(id),
  PRIMARY KEY (classroom_id, position))
```

- 每間課堂只有一列，所以「每堂最多一面、一次一題」由主鍵保證。
- 發布時先刪除該課堂的 cards 再重新插入，達成整批取代。
- 關閉時將 `status` 設為 `closed`，並清空 `payload_json` 與 cards。`version` 保留，以維持單調遞增。
- 舊資料庫啟動時由 `init_db` 建立新表。`SCHEMA_VERSION` 不變，不需要遷移既有資料。

### D3 模組分層（避免循環匯入）

```
activities.py --------> discussion_store.py <-------- quiz.py
      ^                        ^                          ^
      |                        |                          |
      +------------------ discussion.py (Blueprint /discussion) 
```

- `guided_notes/discussion_store.py`：純 SQL 低層函式，只依賴 `sqlite3` 與 `json`。
  - `close_in_transaction(connection, classroom_id)`：必須在呼叫端已開啟的交易內執行，只關閉開啟中的講評並遞增版本。
  - `effective_wall(connection, classroom_id)`：讀取時判斷講評是否有效開啟，回傳 `(version, payload | None)`。有效開啟的條件是 `status='open'`、課堂開放，且沒有準備中或搶答中的活動。
- `activities.py`、`quiz.py` 只匯入 `discussion_store`。`activities` 不匯入 `quiz`，也不匯入 `discussion`。
- `guided_notes/discussion.py`：Blueprint 與業務邏輯（候選、預覽、發布、關閉、教師狀態）。它匯入 `activities`、`quiz`、`discussion_store`，沒有任何模組反向匯入它。
- 替代方案：全部放在 `quiz.py`。不採用的原因是檔案會膨脹，而且 `activities` 撤牆時就得匯入 `quiz`。

### D4 撤牆點與交易

- 下列三處都在既有的 `immediate_transaction` 內呼叫 `discussion_store.close_in_transaction`：
  - `activities.create_activity`：在 INSERT activity 之後。
  - `activities._transition_activity`：只在 `start` 分支呼叫。
  - `activities.close_classroom`：在更新課堂狀態之後；課堂已關閉而提早 return 的分支不呼叫。
- 發布在自己的 `immediate_transaction` 內依序重新檢查：
  1. 教師擁有該課堂
  2. 課堂開放
  3. 沒有未結束活動
  4. 活動屬於本堂且已結束
  5. 題目屬於該活動
  6. 每份選取的 submission 都屬於該活動與題目，且 `is_current=1`
  7. 1 至 26 份、不重複
  8. `expected_version` 等於目前版本
  9. 寫入
- SQLite 的寫入鎖讓「發布」與「建立活動／關課」一定有先後：建立活動先成功，則發布因第 3 項被拒；發布先成功，則建立活動會把它撤掉。
- 讀取時再用 `effective_wall` 檢查一次，這是第二道防線。萬一出現舊資料或遺漏的撤牆點，也不會在有未結束活動或關課後顯示講評。

### D5 卡片排序與標記（本組自行決定）

- 排序鍵：`hmac.new(SECRET_KEY, f"{activity_id}:{submission_pk}", sha256).hexdigest()`，依升冪排序，依序標上「答案 A」到「答案 Z」。
- 確定性：同一份選取無論預覽、發布或重整，順序都相同，所以預覽與發布之間不需要傳遞亂數種子。
- 與順位無關：`submission_pk` 雖然隨受理時間遞增，但經過 HMAC 後與順位不相關，學生也無法影響排序。
- 替代方案：
  - 發布時用 `secrets` 洗牌並存起來：預覽與發布會不一致，必須另外傳遞種子。
  - 依組名排序：可以從標記反推組別。
- `SECRET_KEY` 來自環境變數 `GUIDED_NOTES_SECRET_KEY`，經由既有的 `config.py` 讀取，不寫進 repo；測試使用 `conftest.py` 設定的測試值。本 change 不新增任何機敏設定。

### D6 Payload builder（預覽與發布共用）

`build_payload(activity_row, question, submission_pks)` 回傳下列結構：

```
{"display_number": "1",
 "question_text": "...",            # 示範模式為 ""
 "items": [{"label": "(1)"}, ...],   # 單題為 [{"label": ""}]
 "cards": [{"label": "答案 A",
            "answers": [{"label": "(1)", "text": "..."}, ...]}, ...]}
```

- 這個結構不含 `team_id`、`team_name`、`rank`、`accepted_sequence`、`submission_id`、`submission_pk`，也不含 `item_id`。
- 預覽 API 直接回傳 builder 的結果。發布時在鎖內以同一個 builder 重新計算，並存成 `payload_json`；不採用前端送來的內容。
- 活動結束後不再受理答案，所以預覽之後、發布之前，內容不會改變。

### D7 介面

所有教師 API 都在 `/discussion` 下。錯誤沿用 `{"error": {"code", "message"}}` 格式；路徑含 `/api/`，所以一律回 JSON。

| 方法與路徑 | 輸入 | 成功輸出 |
|---|---|---|
| `GET /discussion/api/classrooms/<cid>` | — | `{classroom_id, version, open, activity_id, question_id, content, cards:[{label, team_name}]}`（教師版，含組名對應） |
| `GET /discussion/api/classrooms/<cid>/activities/<aid>/candidates` | — | `{activity_id, questions:[{question_id, display_number, candidates:[{submission_pk, team_name, answers:[{label,text}]}]}]}` |
| `GET /discussion/api/classrooms/<cid>/activities/<aid>/preview` | query `question_id`、重複的 `submission` | `{content}`（與 D6 相同） |
| `POST /discussion/api/classrooms/<cid>/publish` | JSON `{activity_id, question_id, submissions:[int], expected_version:int}`；標頭 `X-CSRF-Token` | `{version, open:true, content, cards:[{label, team_name}]}` |
| `POST /discussion/api/classrooms/<cid>/close` | JSON `{expected_version:int}`；標頭 `X-CSRF-Token` | `{version, open:false}`；原本就關閉時版本不變 |

錯誤代碼：

| 代碼 | HTTP | 情況 |
|---|---|---|
| `TEACHER_REQUIRED` | 401 | 未登入教師（包含只持有學生證明的瀏覽器） |
| `RESOURCE_NOT_FOUND` | 404 | 課堂不屬於此教師；沿用 `_owned_classroom`，不洩漏課堂是否存在 |
| `ACTIVITY_NOT_FOUND` | 404 | 活動不屬於此課堂 |
| `CLASSROOM_CLOSED` | 409 | 課堂已關閉 |
| `DISCUSSION_UNFINISHED_ACTIVITY` | 409 | 課堂有準備中或搶答中活動 |
| `DISCUSSION_ACTIVITY_NOT_ENDED` | 409 | 選取的活動尚未結束 |
| `DISCUSSION_SELECTION_INVALID` | 400 | 題目不屬於活動、沒有選取、超過 26 份、重複、或不是該題目前有效答案 |
| `DISCUSSION_REQUEST_INVALID` | 400 | 請求格式錯誤（非 JSON 物件、欄位型別錯） |
| `DISCUSSION_STALE` | 409 | `expected_version` 與目前版本不同；訊息為「講評已在其他分頁更新，請重新整理」 |
| `HTTP_400` | 400 | CSRF 缺少或無效（既有全域檢查） |

學生端回應的變更（課堂關閉時回應維持 `{"classroom_ended": true}`，不變）：

- `/quiz/api/student/state` 新增兩個欄位：
  - `discussion: {version:int, open:bool, content: D6 | null}`
  - `results_paused: bool`
  - 講評有效開啟時，`results_paused` 為 `true`；目前活動已結束時，`submissions` 回 `[]`，不含 `winner` 和 `mine`。
- `/quiz/api/student/history` 新增 `results_paused: bool`；暫停時 `activities` 為 `[]`。
- 一致性：quiz 先讀 `effective_wall`，只有在講評沒有開啟時才組裝具名資料。因此任何回應都不會同時出現 `open:true` 與具名結果；最差情況只是回應反映的是發布前一刻的狀態。
- `/activities/api/student/state` 不變。

### D8 教師頁前端（本組自行決定的部分：sessionStorage 草稿）

- 講評區列出本堂已結束的活動（模板已有 `classroom.activities`）。選擇活動後抓 candidates，再選題、勾選答案（顯示組名）。
- 「預覽」呼叫 preview API，並以與學生頁相同的 DOM 呈現函式畫出卡片。
- 「顯示到學生畫面」與「關閉講評」都用 `fetch` POST JSON，並帶 `X-CSRF-Token` 與目前已知的 `version`。
  - 成功：更新已知版本，並就地重畫「目前公開中」區塊（標記與組名對應）。
  - `DISCUSSION_STALE`：顯示「講評已在其他分頁更新，請重新整理」。
  - 其他錯誤：顯示伺服器回傳的訊息。
- 頁面載入時 `GET /discussion/api/classrooms/<cid>` 取得目前版本與公開內容。
- 勾選草稿 `{activity_id, question_id, submissions}` 存在 `sessionStorage`，key 為 `discussion-draft:<classroom_id>`。
  - 讀寫一律包 `try/catch`，失敗時只是不還原。
  - 還原時丟棄不在候選清單內的項目。
- 既有的 `state_version` 輪詢與 reload 不變。

### D9 學生頁前端

- `refresh()` 從 quiz 回應取出 `discussion`，並用 `appliedDiscussionVersion` 忽略版本較舊的回應。
  - `open` 為 true：顯示「答案講評」區塊，依 payload 呈現卡片。所有文字用 `textContent`，CSS 設 `white-space: pre-wrap`。
  - `open` 為 false：隱藏並清空該區塊。
- `results_paused` 為 true：清空每題的結果行，在活動區與歷史區顯示「老師正在講評，結果暫停顯示」。
- 重抓歷史：保留 `refreshHistory(appliedVersion)` 的呼叫字面，讓 `tests/test_classroom_rules.py:333` 不需修改。函式內部把快取 key 改為 `` `${version}:${appliedDiscussionVersion}` ``，所以講評版本改變時也會重抓。
- 連線中斷（對應 SpecKit 016 FR-012）
  - 記錄最後一次成功取得含 `discussion` 欄位之 quiz 回應的時間。
  - 每秒檢查一次，距上次成功達 3 秒就隱藏卡片並顯示「連線中斷，等待恢復」。
  - 回應不是 2xx、無法解析或缺少 `discussion` 欄位，都視為失敗。
  - 恢復後只依新的回應重畫，不使用中斷前快取的卡片。
  - 這個計時器不依賴 `pollInFlight`，所以請求卡住時也能觸發。
- 示範模式：`question_text` 為空字串時，只顯示題號與小題標號。

## Risks / Trade-offs

- [教師兩個分頁不會自動同步講評狀態] → 送出時以 `DISCUSSION_STALE` 拒絕並提示重新整理；教師頁因 `state_version` reload 時也會重新取得狀態。
- [`state_version` 未變、只有講評改變時，學生頁的歷史快取不會失效] → D9 的快取 key 納入 `appliedDiscussionVersion`。
- [HMAC 排序固定：同一份選取每次發布的順序都一樣] → 符合「重整後一致」的要求；順序與順位無關，所以可以接受。
- [標記上限 26] → 單堂組數遠小於 26；超過時以 `DISCUSSION_SELECTION_INVALID` 拒絕。
- [學生模板中有許多既有字串斷言] → 修改時保留既有片段字面，只新增函式與呼叫；每個任務完成後都執行完整測試。
- [新增 `discussion_store.py` 這個第二個新模組] → 這是為了同時滿足「`activities` 不匯入 `quiz`」與「不產生循環匯入」所需的最小拆分。

## Migration Plan

- 部署：更新程式後啟動，`init_db` 會建立兩張新表；舊課堂沒有講評資料時，`version` 視為 0、狀態為關閉。
- 回滾：還原程式即可。新表留在資料庫中不影響既有功能，也可以手動 DROP。
