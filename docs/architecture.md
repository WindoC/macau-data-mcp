# Macau Data MCP 設計

以官方資料為準，按需取得目錄元資料及原始資源。

1. `search_datasets` 以 `/datadir/search` 發現 UUID 和列表元資料。工具支援官方關鍵字及篩選。Agent 可改用同義詞，再按使用者的題目從結果選擇資料集。
2. `get_dataset_info` 用 `/datadir/detail/{id}`、網址清單及個別 API 說明補充詳情。工具回傳統計範圍、欄位和可選資源。資源識別碼與資料集 UUID 各有用途。
3. `read_dataset` 按資源類型解析 HTTP 方法、地址、參數及所需授權，共用既有 HTTPS 讀取流程。MCP 支援有界的 JSON、XML、XLS、XLSX、UTF-8 CSV 及 ZIP 內的表格與 DBF 屬性，回傳來源、目錄更新時間和實際取得時間。[資源實測](resource-access.md)

FastMCP 提供本機 stdio 和 Streamable HTTP。遠端客戶端可透過 FastMCP Gateway 連接公開 Streamable HTTP 端點。 [公開 MCP 端點](https://macau-data-mcp.fastmcp.app/mcp)

資料源擷取限制於政府 HTTPS 網域及同樣符合限制的重新導向。對公眾開放的 APPCODE 由官網詳情按需取得。Agent 可合併多個資料集及引用部門刊物，應保留每個數值的來源、統計期間和單位。現階段元資料直接讀官方目錄，後續可依搜尋覆蓋率和存取成本評估集中索引。

## 上游重試及時限

目錄、資料集、停車場和巴士共用 HTTP 重試。GET、HEAD 及兩個已核實的唯讀 POST（目錄搜尋和巴士改道查詢）可重試連線或讀取逾時、連線重設、暫時 DNS 失敗、傳輸截斷，以及 HTTP 408、429、500、502、503、504。有效的 `Retry-After` 會在剩餘時間容許時遵守。政府端點的 HTTP 403 及可刷新授權的政府 API 閘道 HTTP 401 也會重試。TLS 憑證驗證失敗、未確認唯讀的 POST 和其他永久錯誤會立即回報。

| 環境變數 | 預設值 | 用途 |
| --- | ---: | --- |
| `HTTP_MAX_RETRIES` | 3 | 每個可重試請求在首次嘗試後的最大重試次數。設為 0 停用 |
| `HTTP_RETRY_BACKOFF` | 3 秒 | 等待秒數按重試次數線性增加，預設為 3、6、9 秒 |
| `HTTP_RETRY_MAX_BACKOFF` | 60 秒 | 線性等待上限，較長的 Retry-After 優先 |
| `HTTP_SOCKET_TIMEOUT` | 30 秒 | 一般 HTTP 連線與單次阻塞讀取的等待上限，可設 0.1 至 300 秒 |
| `HTTP_LOW_SPEED_LIMIT` | 16384 | 回應內容的最低平均速度，單位為 bytes/s。設為 0 可停用偵測 |
| `HTTP_LOW_SPEED_TIME` | 15 秒 | 計算下載速度的滑動時間窗，可設 0.1 至 300 秒 |
| `HTTP_OPERATION_TIMEOUT` | 90 秒 | 單個上游操作的總時限，包括所有嘗試、等待和驗證 |
| `MCP_TOOL_TIMEOUT` | 120 秒 | 單次 MCP 工具共用的時限，包括快取等待、順序查詢及多路線查詢 |

每個上游操作以本身的時限和工具剩餘時間中較短者為準。`how_to()` 的 `upstream_guidance` 顯示伺服器實際採用的設定。測試預設時限時，客戶端可以使用 145 秒，讓伺服器有時間自行完成或回報逾時。

一般 HTTP socket 逾時預設為 30 秒，即時巴士和改道為 8 秒，並受剩餘時間限制。每程序限制 8 個進行中的上游 HTTP 嘗試，即時巴士最多佔 4 個。若底層阻塞在時限後才結束，會保留其併發名額至結束。即時巴士方向失敗或逾時會回傳 `upstream_error`，同一次查詢中已成功的方向仍可回傳。

停車場 XML 無法解析或根元素異常，以及目錄和交通事務局 JSON 無法解析，都使用同一個重試上限。格式可解析但必要欄位缺失或應用程式回報錯誤時，工具會回報上游錯誤。JSON 診斷日誌輸出到 stderr，以便 STDIO 的 stdout 專供 JSON-RPC 使用。日誌包含端點主機、已知路徑、HTTP 狀態、媒體類型、XML 診斷分類、嘗試次數、耗時、原因和結果。查詢字串、未知路徑、憑證和回應內文均不記錄。

低速偵測適用於可重試的上游讀取，從收到回應標頭開始計時。每次嘗試獨立計算，排隊、連線、等候標頭及驗證時間不計入。首個完整時間窗過後，若最近 15 秒收到的資料少於 245,760 bytes（預設平均低於 16 KiB/s），以 `reason=low_speed` 結束該次嘗試。取樣間隔最多 0.5 秒。部分內容不會送往驗證或寫入快取。重試沿用原有的次數、等待及截止時間，重新連線從頭下載。若讀取仍在阻塞，原工作執行緒會在讀取返回或 socket 逾時後釋放名額。可在 `how_to()` 的 `upstream_guidance` 查看生效設定。

同一次 MCP 調用的日誌共用隨機 `call_id`。可按此值篩選以下事件：

* `catalogue_lookup` 顯示目錄詳情的快取命中和總耗時，包括等待其他查詢完成載入的時間。
* 上游回傳 HTTP 401 或 403 時，`catalogue_auth_rejected` 記錄該次目錄命中、年齡及是否會刷新。被拒的那份目錄會移除，包括冷讀和最後一次嘗試。政府 API 閘道拒絕授權時，下一次嘗試前會重新取得目錄及授權值，與其他暫時錯誤共用同一操作的重試次數和截止時間。這些狀態碼本身不能證明授權已過期。MCP 工具錯誤可經 HTTP 200 傳回，請檢查工具結果的 `isError` 及伺服器執行日誌。
* `upstream_http` 每次嘗試記錄 `queue_ms`（等候工作執行）、`headers_ms`（開啟連線至取得回應標頭，包括 DNS、TLS 和重新導向）、`body_ms`（讀取內容）、`bytes_read`（已讀位元組）和 `validation_ms`（讀完至該次嘗試結束，包括上游驗證）。未開始的階段為 null。逾時時只計至截止時間。
* `attempt_ms` 是單次嘗試耗時，`retry_delay_ms` 是下次重試前計劃等待的時間。`elapsed_ms` 是該 HTTP 操作至今的累計毫秒數，包含之前的嘗試和等待。同一路徑的重試不可把累計值相加。
* `dataset_read` 記錄成功的原始讀取。`snapshot_ms` 包括快取等候、必要的目錄查詢、下載和快照驗證，`page_ms` 是產生本頁的時間。分析 ZIP 冷讀時，在同一調用中分別查看 `/datadir/detail/…` 和 `/datadir/downloadSingleFile` 的最後一筆 `elapsed_ms`。

## 快取

STDIO 和 Streamable HTTP 使用同一套程序內記憶體快取。各程序按需擷取資料，合併同一快取鍵的併發載入，等待者共享同一次有時限的重試流程。個別等待者的時限到期時可先結束。到達容量上限時先移除最久未使用的項目。超出容量的單一項目仍可回傳給等待中的查詢。驗證及載入成功後才寫入快取。過期項目在查詢時清除，上游失敗時不使用過期快照。

| 快取資料 | 環境變數 | 預設秒數 |
| --- | --- | ---: |
| 目錄搜尋結果頁 | `CACHE_SEARCH_TTL` | 600 |
| 資料集詳情及所選 API 欄位說明 | `CACHE_DATASET_INFO_TTL` | 3600 |
| `read_dataset` 原始資源 | `CACHE_DATASET_RESOURCE_TTL` | 600 |
| 車位空位資料 | `CACHE_PARKING_AVAILABILITY_TTL` | 600 |
| 停車場基本資料 | `CACHE_PARKING_DETAILS_TTL` | 86400 |
| 巴士工具共用的已解析索引 | `CACHE_BUS_NETWORK_TTL` | 21600 |
| 巴士即時路線快照 | `CACHE_BUS_LIVE_TTL` | 30 |
| 巴士工程及改道公告 | `CACHE_BUS_DIVERSIONS_TTL` | 21600 |

`CACHE_ENABLED` 預設為 `true`，可設為 `false` 停用。TTL 使用正整數秒。一般資料可由 `CACHE_DEFAULT_TTL` 設定共用預設值，最低為 600 秒。巴士即時快照與改道公告各有獨立環境變數。即時快照最低 1 秒，改道公告最低 600 秒。快取過期後在下一次查詢才更新。容量可用 `CACHE_MAX_ENTRIES`（預設 128）和 `CACHE_MAX_BYTES`（預設 67,108,864，約 64 MiB）調校。位元組上限按已留存的 Python 物件估算，執行中的下載及解析另用程序記憶體。

目錄詳情按 UUID 共用，沿用 `CACHE_DATASET_INFO_TTL`。公開 API 授權值只隨詳情暫存於程序記憶體。原始讀取、靜態巴士及停車場工具可以重用 `get_dataset_info` 取得的詳情，反向亦然。各 API 欄位說明按資源編號和目錄版本分開快取。`get_dataset_info` 的命中表示完整說明已快取，擷取時間和年齡則以目錄詳情為準。使用已快取的詳情讀取資源時，如資源不存在、API 未發佈或收到 HTTP 404、410，會重新取得詳情並再解析一次。

`read_dataset` 依資料集 UUID、資源選項及上游參數共用原始快照。分頁、欄位篩選、工作表和 ZIP 成員選擇在取得快照後處理。快取過期、淘汰或切換程序後，續頁可能來自另一份快照。

巴士路線資料集的 `kind=file`、`resource=1`（無 `params`）和靜態巴士索引的建立共用同一程序的原始 ZIP 快取。原始快照預設保留 10 分鐘，解析後的索引仍有獨立的 6 小時 TTL。索引沿用 ZIP 的 `retrieved_at`。若 ZIP 可列舉但不符合巴士索引的欄位或幾何要求，移除該份原始快照，讓下一次載入可重新下載。

搜尋、詳情和原始資源在回應頂層附上 `cache`，交通工具在各資料來源附上。欄位包括快取命中 `hit`、載入後經過秒數 `age_seconds` 及設定的 `ttl_seconds`。等待同一次上游載入的查詢會收到 `hit: false`。停用時 `ttl_seconds` 為 0。`retrieved_at` 是原始擷取時間，目錄更新時間及逐筆空位觀察時間仍由來源提供。`how_to` 直接回傳使用說明。

## 交通查詢

`find_parking` 分別快取兩份完整資料，以停車場詳情的 `CP_ID` 對車位快照的 `ID` 合併。工具以停車場座標計算直線距離，保留獨立的車輛入口文字、各類空位、發布狀態及原始更新時間。預設依距離列出附近停車場，包括零空位、未報數量及暫停發布的場地。[停車場測試題目](parking-test-questions.md)

兩個停車場資料集以 `read_dataset` 指定 `kind=api`、`resource=1` 且無 `params` 時，與 `find_parking` 共用同一程序內的 API 回應和 `retrieved_at`。車位及基本資料仍分開驗證，包括 XML、`CarPark` 根節點和唯一識別碼，並沿用上游重試規則。每次讀取按該工具的 TTL 判斷新鮮度。預設原始讀取與空位查詢是 10 分鐘，停車場基本資料查詢是 24 小時。任何一方成功刷新都會更新共用快照。若刷新失敗，另一方仍可在自己的有效期內使用已驗證的快照。

`find_bus_routes` 與 `get_bus_route_stops` 共用 `bus_routes.py` 從同一份交通事務局 ZIP 建立的索引。程式按路線及方向排序站序，用 `POLE_ID` 對站牌和澳門方格網座標。行程搜尋可加入起點及終點附近站牌，轉乘只接駁同一站牌。方案按轉車次數、兩端直線距離合計和乘車站數排序。乘客用方向文字由路線名稱及站序判定，方向代碼另存資料欄。[巴士路線測試題目](bus-route-test-questions.md)

`find_bus_stops` 使用同一個快取索引。WebServices 版 `BUS_STOP.dbf` 存在時優先使用，按 `POLE_ID` 用同一 ZIP 的 `BUS_POLE.shp` 補足缺漏。只有 `BUS_POLE.shp` 的新版 ZIP 以該幾何為主座標來源，要求完整覆蓋站序引用的站牌。核對投影檔的橢球、投影參數及單位後，保留澳門方格網座標供上落車半徑搜尋，並使用 EPSG:8433 和基準轉換 EPSG:8438 轉為 WGS84，以橢球面距離排序及篩選。`archive_members.stop_coordinates` 和 `stop_projection` 記錄主座標來源及投影檔。路線清單取自站序，包含只在末站出現的路線。 [Macao Grid 定義](https://epsg.io/8433) · [WGS84 基準轉換](https://epsg.io/8438)

`get_bus_live_positions` 以交通事務局 `GET /macauweb/routestation/bus` 讀取車輛與站序的關聯。`get_bus_arrivals` 以完整站牌碼取得 ZIP 的經停路線，並共用按路線及 API 方向 `0`／`1` 快取的上游快照。兩個工具保留原始 `staCode` 與重複站序。比對時，`M127/1` 和 `M127_1` 用同一格式。若 `M127` 未附後綴，須有唯一吻合的路線站序才配對該筆站牌。同長度站序若中間只有一筆基本站碼不同，保留其餘吻合位置的配對。實測 101 路即時資料的 `L17` 與 ZIP 的 `TEMP_17_1` 可留作未配對，其餘相同位置仍可核對。兩邊明示不同後綴時亦保留未匹配狀態。快照附擷取時間，來源觀測時間為空。按站工具以相同快照內的序號差計算 `stops_away`，0 代表關聯目標站。末站另有標記，供判讀上車限制。 [交通事務局即時路線 API 樣本](https://bis.dsat.gov.mo/macauweb/routestation/bus?routeName=101&dir=0)

`station_state` 以同筆車輛的 `status` 及所在站序表示回報狀態。`1` 為回報在站，`0` 為回報已離開該筆站序。站點查詢的 `vehicles` 列出仍在目標站之前、狀態已知的巴士，包含已離開較早站點的車。在目標站回報在站或離站的車分別列於 `at_station_vehicles` 和 `departed_vehicles`，狀態未明的候選列於 `unconfirmed_vehicles`。各清單各自套用 `limit`。若路線重複經過同一站牌，已離開前一次站序的車可列為下一次的候選。狀態以快照為準。車型代碼 `1`、`2`、`3` 分別附大巴、中巴、小巴標籤。乘客用 `busPlate` 識別車輛，`busCode` 供資料比對。 [交通事務局巴士地圖圖例](https://bis.dsat.gov.mo/macauweb/map.html?routeCode=0103X&routeName=103X)

`get_bus_diversions` 以只讀表單 `POST /its/RouteChangeMsg/getNewValid.html` 向報站網頁使用的 `bis.dsat.gov.mo:37011` 查詢逐路線公告。按路線快取 6 小時，回傳公告時間文字、暫停及替代站牌原始碼和名稱。保留「尾班車」「工程結束」等期間用語，以及站碼相同但位置不同的替代站描述。公告可包括未生效項目，應按乘車時間判讀。測試樣本未提供每筆公告行車方向。此端點的 HTTPS 非標準埠僅用於這個固定請求位置。 [交通事務局 26A 改道詳情](https://bis.dsat.gov.mo:37011/its/routeChangeMsgWeb.html?action=route&lang=zh_tw&routeName=26A)

Agent 負責把用戶的地名對應至查詢座標或參考站牌，再解釋工具列出的方案。對外核對巴士路線、站牌及改道時，只使用交通事務局巴士專頁及該頁連到的官方資料。[交通事務局巴士專頁](https://www.dsat.gov.mo/dsat/subpage.aspx?a_id=1610598965)
