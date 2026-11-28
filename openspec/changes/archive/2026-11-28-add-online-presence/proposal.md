# Proposal

## Why

教師目前無法即時掌握各組是否仍在線，學生離開或恢復連線也不會反映在課堂頁。新增以加入證明代表瀏覽器參與身分的在線狀態，讓教師在不干擾活動版本與作答交易的情況下查看各組人數，並與 SpecKit 010 的行為保持一致。

## What Changes

- 新增 `activities` 在線狀態需求（ADDED），規範學生心跳與離開通知、伺服器端逾時判定、教師每組在線人數及授權讀取。（本組自行決定，依 SpecKit 010 一致）
- 學生頁每約 1 秒獨立送出心跳；`pagehide` 送離開通知，使用 `sendBeacon`，不支援時使用 `fetch keepalive`。兩者用表單欄位 `csrf_token`。（本組自行決定）
- 以加入證明計算瀏覽器參與者，以每次頁面載入產生的記憶體分頁識別追蹤分頁；分頁識別須驗證格式與長度，離開標記保留 120 秒並拒絕期間內的晚到心跳。（本組自行決定）
- 在線資料存於 SQLite 新資料表；心跳與離開通知不更新 `state_version`，心跳只做一次簡短寫入，不使用 `immediate_transaction`。（本組自行決定）
- 教師頁以獨立在線 API 局部更新所有組別的人數，包含 0 人；以請求序號避免舊回應覆蓋新畫面，讀取失敗時保留原數字並顯示「資料可能已過期」。（本組自行決定）
- 自動測試使用本專案既有 pytest 與 Flask test client；透過頁面 HTML／內嵌 JS 結構檢查前端設定，不新增 JavaScript 測試工具或套件。（本組自行決定）
- 過期分頁紀錄與離開標記僅在教師在線 API 讀取時，以單一限該課堂的 DELETE 清理；心跳不清理。（本組自行決定）
- 時間欄位使用伺服器毫秒或浮點秒精度；測試透過可替換的現在時間函式驗證逾時，不使用真實等待。（本組自行決定）

## Out of Scope

- Google 登入與雲端選檔（Picker）。
- `align-classroom-rules` 的 D13、D22、歷史結果等內容；該 change 已暫停，本 change 不沿用其規則。
- 修改 Guided Notes 程式或資料表、quiz 送出與順位邏輯。
- 學生端顯示其他組在線人數或任何個別學生名稱。
- 因背景分頁降頻／凍結而延長 4 秒離線門檻；此限制由人工實測記錄。

## Capabilities

### New Capabilities

無。

### Modified Capabilities

- `activities`：新增在線狀態需求，明確採 ADDED，不修改既有需求。

## Impact

- `guided_notes/db.py`：初始化 SQLite 在線分頁資料表，重跑 `init-db` 可安全建立；教師在線 API 讀取時以一條限定該課堂的 DELETE 清理過期分頁紀錄及離開標記。
- `guided_notes/activities.py`：新增學生心跳／離開端點及教師在線人數 API；依加入證明查出課堂與組別，驗證課堂開放狀態與教師所有權。
- `guided_notes/templates/activities_student.html`：加入獨立心跳排程、在線事件即時心跳、記憶體分頁識別及 pagehide 離開通知。
- `guided_notes/templates/activities_classroom.html`：新增可局部更新的在線人數區塊及獨立輪詢。
- 自動測試：以 pytest 驗證授權、計數、分頁離開標記、可替換時鐘下的逾時、重連、版本隔離、交易隔離、關課、升級初始化、資料保留與教師 API 清理；以 Flask test client 檢查頁面 HTML／內嵌 JS 的前端設定。
