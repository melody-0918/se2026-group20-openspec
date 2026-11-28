# Proposal

## Why

同一網站中的教師和學生入口目前混用文字連結與按鈕。統一操作與導覽的外觀，讓 Demo 中的重要操作與返回路徑容易辨認。

## What Changes

- **本組 UI 決定**　將現有使用者頁面的操作與導覽連結明確標記為主要或次要按鈕連結。主要操作沿用藍底白字，次要導覽使用白底藍框。
- **本組 UI 決定**　保留原生連結、路由及可用條件。保留關閉課堂的紅色警示樣式與既有狀態文字。

## Capabilities

### New Capabilities

### Modified Capabilities

- `ui-styling` — 增加主要操作與次要導覽連結的一致呈現規則。

## Impact

更新共用本機樣式及含操作連結的模板。UI 分支從 CSV 整合 Commit 建立，協作差異以 CSV Commit 為基底。

## Out of Scope

- 路由、表單、作答、結算、回填、匯出及其他開發中的 Change。
