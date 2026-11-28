# Spec Delta

## ADDED Requirements

### Requirement: 教師頁面資源不存在錯誤返回教師首頁
教師的 activities 瀏覽器頁面因 `RESOURCE_NOT_FOUND` 拒絕請求時，錯誤頁 SHALL 提供「返回教師首頁」連結並指向 `/teacher`，不得連回同一個無法存取的課程或課堂網址；錯誤代碼、訊息與 HTTP 狀態碼維持不變，且他人與不存在的資源回應相同。教師頁面的其他錯誤代碼及學生頁面的錯誤 SHALL 維持既有返回連結。（D04；本組自行決定）

#### Scenario: 開啟他人或不存在的課堂時返回教師首頁
- **WHEN** 已登入教師 A 開啟教師 B 的課堂控制頁，或不存在的課堂控制頁
- **THEN** 系統回傳含 `RESOURCE_NOT_FOUND` 的中文 HTML 錯誤頁及原 HTTP 狀態碼，返回連結文字為「返回教師首頁」並指向 `/teacher`，且不連回該課堂網址

#### Scenario: 開啟他人或不存在的課程時返回教師首頁
- **WHEN** 已登入教師 A 開啟教師 B 的課程頁，或不存在的課程頁
- **THEN** 系統回傳含 `RESOURCE_NOT_FOUND` 的中文 HTML 錯誤頁及原 HTTP 狀態碼，返回連結文字為「返回教師首頁」並指向 `/teacher`，且不連回該課程網址

#### Scenario: 自己課堂的其他錯誤維持返回課堂控制頁
- **WHEN** 教師在自己的課堂操作時發生 `ACTIVITY_ALREADY_ACTIVE` 或 `CLASSROOM_CLOSED` 等非 `RESOURCE_NOT_FOUND` 錯誤
- **THEN** 錯誤頁的返回連結仍為「返回課堂控制頁」並指向該課堂控制頁

#### Scenario: 學生頁面錯誤維持返回學生加入頁
- **WHEN** 學生的加入頁或學生頁發生可預期錯誤
- **THEN** 錯誤頁的返回連結仍為「返回學生加入頁」並指向學生加入頁
