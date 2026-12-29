# 研究進度

- 已重現前端搜尋請求，核對分頁、關鍵字及跨維度篩選。已用兩種頁面大小完整列舉 1,401 個 UUID。
- 已確認匿名詳情 JSON 可提供資源清單和欄位元資料，並測得完整 XLSX 匯出有 1,401 行資料。
- 研究各類篩選複選的交集或聯集語義、分頁排序的穩定性、刪除或下架項目的表現。
- 已驗證三種公開原始資源的讀取，涵蓋 JSON API、XLSX 檔案和 XML 網址。三個樣本的目錄 JSON 可省略 `token`，公開 API 樣本須帶詳情提供的 `APPCODE`。[原始數據取得實測](resource-access.md)
- 已用同一 UUID 命令列入口實測三類資源，並驗證 API 參數、原始檔儲存及網址資源選擇。[最小 PoC](resource-access.md#最小-poc)
- 已加入 FastMCP server，提供搜尋、詳情、資料讀取及 Agent 操作說明，可在本機透過 stdio 或 Streamable HTTP 使用。[MCP 工具](../README_CN.md)
- 已部署至 FastMCP Gateway，提供公開 Streamable HTTP 連線。 [公開 MCP 端點](https://macau-data-mcp.fastmcp.app/mcp)
- 已實作程序內 TTL 快取，分頁共用原始資源，巴士工具共用已解析的索引。STDIO 及 Streamable HTTP 回歸測試涵蓋快取命中與上游失敗後重試。[快取設定](architecture.md#快取)
- 已驗證巴士站 XLSX 跳過開頭空白列後可按原欄名篩選，並從巴士路線 ZIP 的 XLS 站序和 DBF 站名還原 1 號巴士雙向站序。後續可驗證更多來源的授權差異及地理圖形格式。
- 已實測 `find_parking` 按座標排序公共停車場並顯示各類空位，以及 `find_bus_routes` 和 `get_bus_route_stops` 的直達、同站牌轉車、附近上落車站與完整站序查詢。[停車場測試題目](parking-test-questions.md) · [巴士路線測試題目](bus-route-test-questions.md) · [驗收紀錄](mcp-acceptance-2026-12-26.md)
- 核對更新時間與原始內容的關係，確認自動查詢的頻率限制及資源存取條件。
- 評估集中索引、跨語言及同義詞搜尋；以 UUID 和列表元資料驗證同步後再加入本地索引。整理部門刊物作為年度統計及普查口徑的補充來源。

## 下一階段改進方向

### 公開發佈

- GitHub Pages 以 GitHub Actions 發佈 `site/`，入口提供繁體中文和英文。網站內容更新合併到 `master` 後會自動部署。[專案網站](https://windoc.github.io/macau-data-mcp/)
- 發佈 PyPI 前，對齊 `pyproject.toml`、`uv.lock`、MCP 伺服器及 `server.json` 的版本。合併 PR 後需在 `master` 手動執行 **Publish to PyPI** 並勾選發佈。確認從 PyPI 安裝的新版本可列出預期工具，且套件說明包含 `mcp-name` 標記，再執行 **Publish to MCP Registry**。Registry 使用 GitHub OIDC 驗證並登記 PyPI／STDIO 和公開 Streamable HTTP。 [PyPI 發佈工作流程](https://github.com/WindoC/macau-data-mcp/actions/workflows/publish-pypi.yml) · [Registry 發佈說明](https://modelcontextprotocol.io/registry/github-actions)

### 讓 `find_parking` 涵蓋私人商場停車場

待後續評估。現階段以交通事務局的公共停車場及車位資料提供附近查詢。

- 優先查商場或營運方是否提供可重用的公開或授權資料，核實停車場名稱、座標、車輛入口及適用車種。
- 如有實時空位資料，核對各類車位的定義、原始更新時間及可查詢頻率。如只提供位置、入口或總容量，仍可評估是否納入附近搜尋，並將即時空位標為未知。
- 核對可用識別碼及與現有停車場資料的重疊，避免把同一停車場重複列出。驗收時檢查公共及私人停車場能否按距離一起排序，並保留每筆資料的來源及空位狀態。
