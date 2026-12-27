# Macau Data MCP 設計

以官方資料為準，即時搜尋元資料，按需取得原始資源。

1. `search_datasets` 以 `/datadir/search` 發現 UUID 和列表元資料。工具支援官方關鍵字及篩選。Agent 可改用同義詞，再按使用者的題目從結果選擇資料集。
2. `get_dataset_info` 用 `/datadir/detail/{id}`、網址清單及個別 API 說明補充詳情。工具回傳統計範圍、欄位和可選資源。資源識別碼與資料集 UUID 各有用途。
3. `read_dataset` 按資源類型解析 HTTP 方法、地址、參數及所需授權，共用既有 HTTPS 讀取流程。MCP 支援有界的 JSON、XML、XLS、XLSX、UTF-8 CSV 及 ZIP 內的表格與 DBF 屬性，回傳來源、目錄更新時間和實際取得時間。[資源實測](resource-access.md)

FastMCP 提供本機 stdio 和 Streamable HTTP。遠端客戶端可透過 FastMCP Gateway 連接公開 Streamable HTTP 端點。 [公開 MCP 端點](https://macau-data-mcp.fastmcp.app/mcp)

資料源擷取限制於政府 HTTPS 網域及同樣符合限制的重新導向。對公眾開放的 APPCODE 由官網詳情按需取得。Agent 可合併多個資料集及引用部門刊物，應保留每個數值的來源、統計期間和單位。現階段元資料直接讀官方目錄，後續可依搜尋覆蓋率和存取成本評估集中索引。

## 交通查詢

`find_parking` 每次讀取一份完整的停車場詳情和一份完整的車位快照，以 `CP_ID` 對 `ID` 合併。工具以停車場座標計算直線距離，保留獨立的車輛入口文字、各類空位、發布狀態及原始更新時間。預設依距離列出附近停車場，包括零空位、未報數量及暫停發布的場地。[停車場測試題目](parking-test-questions.md)

`find_bus_routes` 與 `get_bus_route_stops` 共用 `bus_routes.py` 從同一份交通事務局 ZIP 建立的索引。程式按路線及方向排序站序，用 `POLE_ID` 對站牌和澳門方格網座標。行程搜尋可加入起點及終點附近站牌，轉乘只接駁同一站牌。方案按轉車次數、兩端直線距離合計和乘車站數排序。乘客用方向文字由路線名稱及站序判定，方向代碼另存資料欄。[巴士路線測試題目](bus-route-test-questions.md)

Agent 負責把用戶的地名對應至查詢座標或參考站牌，再解釋工具列出的方案。對外核對巴士路線、站牌及改道時，只使用交通事務局巴士專頁及該頁連到的官方資料。[交通事務局巴士專頁](https://www.dsat.gov.mo/dsat/subpage.aspx?a_id=1610598965)
