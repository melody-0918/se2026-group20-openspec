## MODIFIED Requirements

### Requirement: 以已結算的固定版本結果回填（R10、D06、D07、D10、D11、D14）

系統 MUST 只接受已結束且已結算、符合活動固定講義版本的結果，由有權教師確認回填。每題只寫入該題勝組對應的答案；題組的所有填空均使用同一勝組。無勝組的題目 SHALL 略過。寫入 MUST 僅影響原來源的目標答案格，保留其他內容、標號及格式。

結果未就緒時 MUST 維持 `409 RESULT_NOT_READY` 並依原因分開提示；勝組資料缺失或不符時 MUST 拒絕且不得推測勝組（Issue #19 C1-B、C1-C）。

正式 Quiz 活動結束時即固定結算。正式 Provider 對尚未結束的活動回傳 `closed=False`、`settled=False`，對已結束且資料有效的活動回傳 `closed=True`、`settled=True`。已結束未結算的狀態不適用於正式流程。活動不存在或教師無權時，Provider 回傳 `None`。正式結算每題提供一筆結果，題組列出同一勝組的所有 `item_id` 及答案，識別碼完整且唯一。無勝組時 `winner_id=None` 且 `answers=()`。

#### Scenario: 同一勝組的全部小題回填
- **WHEN** 教師確認已結算的活動回填，其中有一個勝出題組與一個無勝組題目
- **THEN** 系統把同一勝組的小題答案各自寫入原來源對應填空，保留小題標號與合併格式，並略過無勝組題目

#### Scenario: 活動尚未結束或快照未就緒
- **WHEN** 請求回填的活動尚未結束，或 Notes 收到 `closed=False` 或 `settled=False` 的快照
- **THEN** Notes 回報 `409 RESULT_NOT_READY`，且不讀取或寫入 Sheets

#### Scenario: Provider 拒絕與固定講義不符的活動題號
- **WHEN** 正式 Quiz Provider 載入活動的持久化題號時，發現題號不存在於活動固定的講義版本
- **THEN** Provider 以 `404 CATALOG_NOT_FOUND` 先行拒絕。Notes 保留該錯誤回應，且不進入快照比對，也不讀取或寫入 Sheets

#### Scenario: Notes 拒絕不合法的輸入快照
- **WHEN** Notes 收到的快照版本不符，或其 `question_id` 或 `item_id` 缺少、重複或不在固定清單
- **THEN** Notes 回報 `409 RESULT_CATALOG_MISMATCH`，且不讀取或寫入 Sheets

#### Scenario: 回填指定活動時核對課程與歷史版本
- **WHEN** 已獲授權的教師從課程頁選擇回填，活動屬於另一門課程或不存在，或結算快照指向同一講義較新的版本
- **THEN** 系統對不可用活動回報 `ACTIVITY_NOT_FOUND`，對與活動固定版本不符的快照回報 `RESULT_CATALOG_MISMATCH`，且不讀取或寫入 Sheets
- **AND** 已關課的歷史活動若屬於所選課程並有符合固定版本的已結算結果，仍可預覽及確認回填

#### Scenario: 活動準備中或搶答中時要求回填預覽（Issue #19 C1-C）
- **WHEN** 教師以準備中或搶答中活動的識別碼要求回填預覽
- **THEN** 系統回報 `409 RESULT_NOT_READY`，訊息為「活動尚未結束，請先結束活動再回填。」
- **AND** 系統不向結算 Provider 取得快照，也不讀取或寫入 Sheets

#### Scenario: 已結束活動的結算結果尚未完成或無法取得（Issue #19 C1-C）
- **WHEN** 活動已結束，但結算 Provider 回傳 `settled=False` 的快照，或以 `RESULT_NOT_READY` 表示無法提供結果
- **THEN** 系統回報 `409 RESULT_NOT_READY`，訊息為「活動已結束，但結算結果尚未完成，請稍後再試。」
- **AND** 系統不讀取或寫入 Sheets

#### Scenario: 部分題目無勝組時只略過該題（D07、Issue #19 C1-C）
- **WHEN** 已結束且已結算的活動中，部分題目沒有勝組，其他題目有勝組
- **THEN** 預覽只列出有勝組題目的目標格，並顯示略過的題數
- **AND** 教師可以正常確認回填，無勝組題目的答案格保持原狀

#### Scenario: 勝組資料缺失或與講義不符時阻止寫入（Issue #19 C1-B）
- **WHEN** 快照中某題有勝組但缺少該題部分填空的答案、無勝組卻附帶答案、勝組識別碼空白或格式不符，或結果項目不是結算結果格式
- **THEN** 系統回報 `409 RESULT_CATALOG_MISMATCH`，不讀取或寫入 Sheets
- **AND** 系統不以組名、其他組別答案或來源既有內容推測或補上勝組

## ADDED Requirements

### Requirement: 全部題目無勝組時不提供確認回填（D07、Issue #19 C1-C）

已結束且已結算的活動中，若所有題目都沒有勝組，系統 SHALL 照常提供回填預覽並顯示略過題數，同時在預覽中標示沒有可回填的內容，並停用「確認回填」。系統 MUST 在伺服器端以 `409 WRITEBACK_NOTHING_TO_WRITE` 拒絕這類確認回填，訊息為「所有題目都沒有勝組，沒有可回填的內容。」，不讀取或寫入 Sheets，也不記錄為已完成或已嘗試回填。

#### Scenario: 全部無人作答時顯示略過預覽並停用確認
- **WHEN** 教師對已結束、全部題目都無人作答的活動要求回填預覽
- **THEN** 系統回傳 200 預覽，顯示略過全部題數，並顯示「所有題目都沒有勝組，沒有可回填的內容。」
- **AND** 預覽標示沒有可回填的內容，「確認回填」按鈕為停用狀態

#### Scenario: 直接送出確認回填被伺服器拒絕
- **WHEN** 教師略過停用的按鈕，直接對全部無勝組的活動送出確認回填
- **THEN** 系統回報 `409 WRITEBACK_NOTHING_TO_WRITE`，訊息為「所有題目都沒有勝組，沒有可回填的內容。」
- **AND** 系統不讀取或寫入 Sheets，該活動的回填紀錄不被標示為已嘗試或已完成
