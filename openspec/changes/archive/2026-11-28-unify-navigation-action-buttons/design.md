# Design

## Context

`app.css` 已提供 52px 高度、藍底白字操作按鈕、鍵盤焦點及關閉課堂的紅色樣式。十份 Jinja 模板中有七份含操作或導覽連結。

## Goals / Non-Goals

- **Goals**　統一連結的基本樣式，區分主要、次要及危險操作，窄螢幕可換行。
- **Non-Goals**　沿用原連結網址、Jinja 條件、表單及腳本，無新增路由、資料或憑證設定。

## Decisions

- `button-link` 沿用現有按鈕的尺寸、字級及藍底白字。搭配 `button-link--secondary` 顯示白底藍框，涵蓋返回路徑、列表與 Notes 回填入口。
- 同組操作使用可換行的容器。已結束活動結果區保留活動識別碼，CSV 為主要按鈕，Notes 回填為次要按鈕。原有排序腳本仍只更新結果節點。
- 導覽沿用原生連結與鍵盤操作，關閉課堂沿用紅色警示。教師登入、下載和回填沿用既有路由、權限及錯誤回應。

## Risks / Trade-offs

UI 分支以 CSV 整合 Commit 為基底，讓下載入口可一併驗收。審查差異以該 CSV Commit 為基準。
