# Macau Data MCP 設計

以官方資料為準，按需取得目錄元資料及原始資源。

1. `search_datasets` 以 `/datadir/search` 發現 UUID 和列表元資料。工具支援官方關鍵字及篩選。Agent 可改用同義詞，再按使用者的題目從結果選擇資料集。
2. `get_dataset_info` 用 `/datadir/detail/{id}`、網址清單及個別 API 說明補充詳情。工具回傳統計範圍、欄位和可選資源。資源識別碼與資料集 UUID 各有用途。
3. `read_dataset` 按資源類型解析 HTTP 方法、地址、參數及所需授權，共用既有 HTTPS 讀取流程。MCP 支援有界的 JSON、XML、XLS、XLSX、UTF-8 CSV 及 ZIP 內的表格與 DBF 屬性，回傳來源、目錄更新時間和實際取得時間。[資源實測](resource-access.md)

FastMCP 提供本機 stdio 和 Streamable HTTP。遠端客戶端可透過 FastMCP Gateway 連接公開 Streamable HTTP 端點。 [公開 MCP 端點](https://macau-data-mcp.fastmcp.app/mcp)

資料源擷取限制於政府 HTTPS 網域及同樣符合限制的重新導向。對公眾開放的 APPCODE 由官網詳情按需取得。Agent 可合併多個資料集及引用部門刊物，應保留每個數值的來源、統計期間和單位。現階段元資料直接讀官方目錄，後續可依搜尋覆蓋率和存取成本評估集中索引。

## 快取

STDIO 和 Streamable HTTP 使用同一套程序內記憶體快取。各程序按需擷取資料，合併同一快取鍵的併發載入，並在後續使用時清除過期項目。到達容量上限時先移除最久未使用的項目。超出容量的單一項目仍可回傳給等待中的查詢。上游錯誤及載入失敗會在下一次查詢時重試。

| 快取資料 | 環境變數 | 預設秒數 |
| --- | --- | ---: |
| 目錄搜尋結果頁 | `CACHE_SEARCH_TTL` | 600 |
| 資料集詳情及所選 API 欄位說明 | `CACHE_DATASET_INFO_TTL` | 3600 |
| `read_dataset` 原始資源 | `CACHE_DATASET_RESOURCE_TTL` | 600 |
| 車位空位資料 | `CACHE_PARKING_AVAILABILITY_TTL` | 600 |
| 停車場基本資料 | `CACHE_PARKING_DETAILS_TTL` | 86400 |
| 巴士工具共用的已解析索引 | `CACHE_BUS_NETWORK_TTL` | 21600 |

`CACHE_ENABLED` 預設為 `true`，可設為 `false` 停用。`CACHE_DEFAULT_TTL` 可覆蓋未個別設定的 TTL。TTL 使用正整數秒，小於 600 秒會調升至 600。容量可用 `CACHE_MAX_ENTRIES`（預設 128）和 `CACHE_MAX_BYTES`（預設 67,108,864，約 64 MiB）調校。位元組上限按已留存的 Python 物件估算，執行中的下載及解析另用程序記憶體。

`read_dataset` 依資料集 UUID、資源選項及上游參數共用原始快照。分頁、欄位篩選、工作表和 ZIP 成員選擇在取得快照後處理。快取過期、淘汰或切換程序後，續頁可能來自另一份快照。公開 API 的授權值在擷取時按需取得。

搜尋、詳情和原始資源在回應頂層附上 `cache`，交通工具在各資料來源附上。欄位包括快取命中 `hit`、載入後經過秒數 `age_seconds` 及設定的 `ttl_seconds`。等待同一次上游載入的查詢會收到 `hit: false`。停用時 `ttl_seconds` 為 0。`retrieved_at` 是原始擷取時間，目錄更新時間及逐筆空位觀察時間仍由來源提供。`how_to` 直接回傳使用說明。

## 交通查詢

`find_parking` 獨立快取兩份完整資料，以停車場詳情的 `CP_ID` 對車位快照的 `ID` 合併。工具以停車場座標計算直線距離，保留獨立的車輛入口文字、各類空位、發布狀態及原始更新時間。預設依距離列出附近停車場，包括零空位、未報數量及暫停發布的場地。[停車場測試題目](parking-test-questions.md)

`find_bus_routes` 與 `get_bus_route_stops` 共用 `bus_routes.py` 從同一份交通事務局 ZIP 建立的索引。程式按路線及方向排序站序，用 `POLE_ID` 對站牌和澳門方格網座標。行程搜尋可加入起點及終點附近站牌，轉乘只接駁同一站牌。方案按轉車次數、兩端直線距離合計和乘車站數排序。乘客用方向文字由路線名稱及站序判定，方向代碼另存資料欄。[巴士路線測試題目](bus-route-test-questions.md)

`find_bus_stops` 使用同一個快取索引。以 WebServices 版 `BUS_STOP.dbf` 為主要座標來源，按 `POLE_ID` 用同一 ZIP 的 `BUS_POLE.shp` 補足缺漏。核對投影檔的橢球、投影參數及單位後，使用 EPSG:8433 和基準轉換 EPSG:8438 將站牌座標轉為 WGS84，以橢球面距離排序及篩選。路線清單取自站序，包含只在末站出現的路線。 [Macao Grid 定義](https://epsg.io/8433) · [WGS84 基準轉換](https://epsg.io/8438)

Agent 負責把用戶的地名對應至查詢座標或參考站牌，再解釋工具列出的方案。對外核對巴士路線、站牌及改道時，只使用交通事務局巴士專頁及該頁連到的官方資料。[交通事務局巴士專頁](https://www.dsat.gov.mo/dsat/subpage.aspx?a_id=1610598965)
