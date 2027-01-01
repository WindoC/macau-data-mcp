# Macau Data MCP

[English](README.md) · [專案網站](https://windoc.github.io/macau-data-mcp/) · [Official MCP Registry](https://registry.modelcontextprotocol.io/?q=macau-data-mcp)

讓 Agent 搜尋澳門政府開放數據、核對資料集口徑，再按需讀取原始記錄。沿用 `macau-law-mcp` 的 FastMCP 工具與 Agent 指引做法。數據來自政府平台及資料集指向的澳門政府來源。

| MCP 工具 | 用途 |
| --- | --- |
| `how_to` | 取得工具總覽，或以 `tool` 查指定工具的參數、範例、回傳內容及限制 |
| `search_datasets` | 以關鍵字及條件搜尋官方目錄，取得 UUID、摘要、部門和格式 |
| `get_dataset_info` | 查資料集定義、欄位和資源，並取得所選 API 的方法和參數 |
| `read_dataset` | 按 UUID 讀取 JSON、XML、Excel 或 UTF-8 CSV，並可列出 ZIP 內可讀的資料表及讀取 Shapefile 的 DBF 屬性 |
| `find_parking` | 按距離列出附近的公共停車場，附各類空位、發布狀態、車輛入口及車位更新時間 |
| `find_bus_stops` | 用 WGS84 經緯度查附近巴士站牌及經停路線 |
| `find_bus_routes` | 用站名或站牌編號找直達及同站牌轉車方案 |
| `get_bus_route_stops` | 按路線及方向列出完整站序、站牌編號及澳門方格網座標 |
| `get_bus_live_positions` | 按路線及方向查看巴士回報的關聯站點、車牌和車型 |
| `get_bus_arrivals` | 按完整站牌碼查即將到來的巴士，分別列出已回報在站或離站的車輛 |
| `get_bus_diversions` | 按路線查官方工程及改道公告，附實施時段、暫停站及替代站 |

## 連接公開伺服器

支援遠端 Streamable HTTP 的客戶端可使用以下 MCP 伺服器網址。若客戶端要求選擇驗證方式，請選擇**無需驗證**。 [FastMCP Gateway 端點](https://macau-data-mcp.fastmcp.app/mcp)

```text
https://macau-data-mcp.fastmcp.app/mcp
```

## 從 PyPI 安裝

安裝 `uv` 後，可用以下指令從 PyPI 安裝套件並啟動 STDIO 伺服器。`uv` 會按需取得 Python 3.12 和套件依賴，無需自行提供 API key。查詢時需要連線到澳門政府資料來源。 [uv 安裝說明](https://docs.astral.sh/uv/getting-started/installation/) · [PyPI 套件](https://pypi.org/project/macau-data-mcp/)

```powershell
uvx --python 3.12 macau-data-mcp
```

如已用 GitHub Release 版登記 `macau-data`，切換至 PyPI 版前可先移除原有登記。

### Codex

```powershell
codex mcp add macau-data -- uvx --python 3.12 macau-data-mcp
codex mcp get macau-data
```

### Claude Code

```powershell
claude mcp add --transport stdio --scope user macau-data -- uvx --python 3.12 macau-data-mcp
claude mcp get macau-data
```

## 從 GitHub Release 安裝

安裝 `uv` 和 Git。如要從 GitHub 安裝指定版本並以 STDIO 啟動，請把指令中的 `RELEASE_TAG` 換成所選的 GitHub 發佈標籤，保留開頭的 `v`。首次安裝需要連線到 GitHub 和 PyPI，查詢時需要連線到澳門政府資料來源。 [uv 安裝說明](https://docs.astral.sh/uv/getting-started/installation/) · [GitHub Releases](https://github.com/WindoC/macau-data-mcp/releases)

### Codex

```powershell
codex mcp add macau-data -- uvx --python 3.12 --from git+https://github.com/WindoC/macau-data-mcp@RELEASE_TAG macau-data-mcp
codex mcp get macau-data
```

重新開啟 Codex 工作階段即可使用。 [Codex MCP 設定](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)

### Claude Code

```powershell
claude mcp add --transport stdio --scope user macau-data -- uvx --python 3.12 --from git+https://github.com/WindoC/macau-data-mcp@RELEASE_TAG macau-data-mcp
claude mcp get macau-data
```

在 Claude Code 輸入 `/mcp` 查看連線狀態。兩個客戶端都可用「用 Macau Data MCP 搜尋『停車場』，列出第一個資料集的名稱和來源」試查。 [Claude Code MCP 設定](https://code.claude.com/docs/en/mcp)

## 從原始碼在本機運行

需要 Python 3.12 以上及 `uv`。從專案根目錄執行。

```powershell
uv sync --locked
uv run --locked macau-data-mcp --transport stdio
```

Codex 專案設定已放在 [`.codex/config.toml`](.codex/config.toml)。在此專案開啟新的受信任 Codex 工作階段，`macau-data` 會用 stdio 啟動。可在專案目錄用 `codex mcp get macau-data` 檢查設定。 [Codex 專案設定](https://developers.openai.com/zh-Hans/docs/config-file/config-basic)

例如，支援 `mcpServers` 設定的客戶端可用以下範例，將 `<PROJECT_DIR>` 換成專案根目錄的絕對路徑。

```json
{
  "mcpServers": {
    "macau-data": {
      "command": "uv",
      "args": ["--directory", "<PROJECT_DIR>", "run", "--locked", "macau-data-mcp"]
    }
  }
}
```

在本機測試 Streamable HTTP 時，可啟動本機端點 `http://127.0.0.1:8000/mcp`。

```powershell
uv run --locked macau-data-mcp --transport http --port 8000
```

HTTP 啟動器綁定 loopback，供本機開發及測試。對外部署時需另行配置 HTTPS、身份驗證與流量限制。 [FastMCP 傳輸說明](https://gofastmcp.com/docs/getting-started/quickstart)

## Agent 查詢範例

- **想知道工具點用？** 先呼叫 `how_to()` 看工具總覽，再傳入 `{"tool":"find_bus_routes"}` 等工具名稱查詳細說明和可直接使用的範例。
- **官也街附近仲有冇位泊車？** 呼叫 `find_parking`，傳入 `{"place":"官也街"}`。也可以用 `{"place":"氹仔客運碼頭"}`，或傳入目前位置或目的地的 `latitude`、`longitude`。如要查全個氹仔的原始記錄，可用 `read_dataset` 篩選停車場資料的 `zone_C`，讀齊車位記錄後以 `CP_ID`、`ID` 合併。
- **點樣查兩個地圖定位點之間嘅巴士？** 對兩個定位點各呼叫一次 `find_bus_stops`，再把兩端回傳的 `code` 清單傳給 `find_bus_routes` 的 `from_stop` 和 `to_stop`。`how_to(tool="find_bus_routes")` 有完整的三次呼叫範例。
- **關閘去媽閣，除咗 1 號仲有咩車？** 呼叫 `find_bus_routes`，傳入 `{"from_stop":"關閘","to_stop":"媽閣","exclude_routes":["1"],"max_transfers":0}`。省略 `max_transfers` 時可轉車最多兩次。可用 `M1_2` 等站牌編號限定上車點。
- **1 號巴士由媽閣返關閘經邊啲站？** 呼叫 `get_bus_route_stops`，傳入 `{"route_no":"1","direction":"B"}`。省略方向會按路線 ID 和方向分別列出站序。
- **102 號巴士而家去到邊？** 呼叫 `get_bus_live_positions`，傳入 `{"route_no":"102"}` 查兩個方向。可傳入 `"direction":0` 或 `"direction":1` 限定 DSAT 即時方向，匹配到 ZIP 方向時可用 `display_label` 顯示乘客方向。
- **海邊新街有咩車就到？** 呼叫 `get_bus_arrivals`，傳入 `{"stop_code":"M127_1","limit":2}`。可加 `route_no` 限定路線。用 `vehicles` 看即將到來的車，以 `busPlate` 認車。
- **26A 有冇改道？** 呼叫 `get_bus_diversions`，傳入 `{"route_no":"26A"}`，再以預計乘車時間核對公告的實施時段。
- **澳門總人口、常住人口和外地僱員**。用各自的官方名詞搜尋，核對統計定義與參考期。勞工局部分 API 要求 `year` 和 `month`，例如 `{"year":"2026","month":"09"}`。目錄沒有命中的普查指標可另查官方刊物。
- **十年工作收入、GDP 與人均 GDP**。針對年度區間用 `params: {"lang":"zh-MO","from_year":2016,"to_year":2025}`，核對回應的 `series.periodType` 及 `series.unit`。年內季度 GDP 可依口徑加總。全年收入中位數查官方年度數字。

`read_dataset` 預設選檔案、API、網址中第一個可用類型。`kind` 和從 1 開始的 `resource` 可指定資源。`where` 以原始欄位名稱作精確比對。每頁預設 25 筆，上限 200 筆及 96 KiB 的記錄內容，用 `next_offset` 續讀。原始回應限制為 32 MiB。資料集、資源選項及上游參數一致時，分頁和本地篩選共用快取快照。需要跨頁使用同一快照時，請核對各頁的 `retrieved_at`。

`find_parking` 預設搜尋直線 2 公里內最近的 3 筆，`radius_m` 及 `limit` 可調。工具分別快取完整停車場資料及車位資料，按編號合併，按停車場公開座標的直線距離排序。零空位的停車場亦可入選。`updated_at` 是車位記錄的澳門時間。[停車場資料](https://data.gov.mo/Detail?id=ac55c2f1-780a-4dc8-875f-851b2203b706) · [車位資料](https://data.gov.mo/Detail?id=ea50a770-cc35-47cc-a3ba-7f60092d4bc4)

`space_type` 預設為 `any`，包括未報數量或暫停發布的停車場。可指定 `car`（來源汽車欄）、`light_car`（有輕型汽車收費資料的場地）、`motorcycle`、`electric_car`、`electric_motorcycle` 或 `accessible`。例如 `{"place":"氹仔客運碼頭","space_type":"motorcycle"}` 會列出有發布電單車空位數量的場地，數量為零亦可入選。每筆的 `available_spaces_by_type` 列出五類數量，`0` 表示零空位，`null` 表示沒有可用的發布數量。選定類別時，`available_spaces` 顯示該類數量。`any` 的 `available_spaces` 為 `null`，各類數字分開使用。

`availability_status` 區分有空位（`available`）、已報數量均為零（`no_reported_vacancies`）、沒有可用數量（`unknown`）和暫停發布（`suspended`）。暫停發布時各類數量顯示為 `null`。`parking_within_radius` 為篩選後、套用 `limit` 前的停車場總數，`available_within_radius` 為其中有空位的停車場數。公開車位 API 沒有獨立的重型車空位欄。[車位欄位定義](https://data.gov.mo/Detail?id=ea50a770-cc35-47cc-a3ba-7f60092d4bc4)

地名目前支援官也街、氹仔客運碼頭及其常用別名。定位採用已核對的旅遊局公開網頁地圖座標。其他地名可傳入已核實的座標。土地工務局另有街道和興趣點查詢的地理資訊應用程式庫，服務端點及安全令牌須申請。[官也街](https://www.macaotourism.gov.mo/zh-hant/sightseeing/other-attractions/rua-do-cunha) · [入境口岸](https://www.macaotourism.gov.mo/zh-hant/travelessential/before-you-travel/ports-of-entry) · [地理資訊應用程式庫申請資料](https://www.dscc.gov.mo/files/applicationForm/MAPAPI_CHT.pdf)

Excel 以第一個非空白列作表頭，`sheet` 可選取工作表。ZIP 回傳分頁的 `members` 清單，`archive_member` 接受清單中的完整路徑或唯一檔名。支援 ZIP 內的 XLS、XLSX、UTF-8 CSV 及 DBF 資料表，展開後整包上限為 128 MiB。Shapefile 的站點、路段等屬性可由 DBF 查詢，地理圖形及座標轉換目前未支援。

此版本可讀取不需平台登入的政府 HTTPS 資源。來源授權、欄位和統計口徑依資料集而異。

## 資料時效

目錄搜尋、原始資源和車位空位預設快取 10 分鐘，資料集詳情 1 小時，巴士索引 6 小時，停車場基本資料 24 小時。快取命中時保留原始擷取時間 `retrieved_at`。回答車位空位問題時，以記錄的 `updated_at` 為澳門時間的觀察時間。[快取欄位及環境設定](docs/architecture.md#快取)

讀取巴士路線資料集時，`read_dataset` 指定 `kind="file"`、`resource=1` 並省略 `params`，可與同一伺服器程序中建立靜態巴士索引的流程共用原始 ZIP 快取。

讀取兩個停車場資料集時，`read_dataset` 指定 `kind="api"`、`resource=1` 並省略 `params`，可與同一程序的 `find_parking` 共用已驗證的 API 快照。原始讀取仍預設以 10 分鐘為有效期。一旦原始讀取成功刷新快照，`find_parking` 可立即使用新版資料。

## 巴士搜尋 POC

巴士工具共用從同一份官方 ZIP 建立並快取的站序和站牌索引。站序來自 `BUS_ROUTE_SEQ.xls`，按 `ROUTE_ID`、`DIRECTION` 分組及數字 `SEQ` 排序，只計有 `POLE_ID` 的列。按 `POLE_ID` 對應 `BUS_POLE.dbf` 的站名和站牌。澳門方格網 X/Y 座標優先使用 WebServices 版 `BUS_STOP.dbf`，缺漏由 `BUS_POLE.shp` 補足。新版 ZIP 沒有該表時，座標全部取自 `BUS_POLE.shp`。[巴士路線資料](https://data.gov.mo/Detail?id=e7b2e84d-3333-42f0-b676-64ce95306f0d)

`find_bus_stops` 必須提供 WGS84 經緯度，預設列出直線 500 米內最近的 10 個站牌。可設定 `radius_m` 為 1 至 10,000 米（含邊界），`limit` 為 1 至 20。結果含官方站名、站點別名、完整站牌 `code`、`pole_id`、經緯度、直線距離及靜態路線。同名站牌各自列出。`poles_without_coordinates` 為缺少可用座標的站牌數量。距離只反映站牌遠近，步行路線和到站時間須另查。

`find_bus_routes` 精確比對站名或編號，無精確匹配時用站名開頭並列出實際匹配的站牌。每程上車站序須早於下車站序，循環線只搜尋官方資料已有的站序。POC 只接駁相同 `POLE_ID`，跨站牌步行、任意地名定位、班次及等車時間有待接入相應資料。結果附 ZIP 成員、平台更新及擷取時間。

兩端也可各傳入 1 至 20 個完整站牌編號，例如 `{"from_stop":["M124_1","M127_1"],"to_stop":"M118_1"}`。重複站牌只搜尋一次，未知編號會回報參數錯誤。兩端半徑預設為 0，只查指定站牌。要報告原定位點到上落車站牌的直線距離，可用實際上落車站牌編號回查附近站牌結果。

乘客使用每程的 `display_label`，例如「50 號往路環市區」。`route_no` 保留公開路線號碼，`direction` 保留 A／B／C 供資料核對。方向由官方路線名稱及站序判定，循環線在可唯一辨認的折返站前後分別顯示方向。未能辨認時，`display_label` 只顯示路線號碼，`passenger_direction` 為 `null`。預設最多列出 5 個不同方案，可同時包括直達和轉車。指定 `max_transfers=0` 時只查直達。

可步行到其他站牌時，傳入 `access_radius_m` 或 `egress_radius_m`，例如 `{"from_stop":"M67_1","to_stop":"T320_1","access_radius_m":250}`。兩端的半徑可獨立設定，預設為 0。工具用澳門方格網座標計算候選站牌與原配對站牌之間的直線距離，按轉車次數、兩端直線距離合計、乘車站數排序。結果的 `access`、`egress` 各附參考站牌及直線距離，實際步行路線和時間需另行核對。對外核對路線、站牌和臨時改道時，只使用交通事務局巴士專頁及該頁連到的官方資料。[交通事務局巴士專頁](https://www.dsat.gov.mo/dsat/subpage.aspx?a_id=1610598965)

## 即時巴士及改道

`get_bus_live_positions` 保留原始站碼、站序及循環線的重複站牌。DSAT 即時方向為 `0` 或 `1`，可配對到 ZIP 的 `A`、`B` 或 `C`。`station_state` 是巴士相對該筆站序的回報狀態，結果附快照擷取時間。

`get_bus_arrivals` 接受 `M127_1` 或 `M127/1` 等完整站牌碼。工具由 ZIP 找出經停路線，再逐方向核對即時站序。`stops_away` 是站序差，已回報在站和離站的車各自列出。遇到即時與 ZIP 站碼不符，部分站牌可能無法配對。資料沒有以分鐘計的預計到站時間。

`get_bus_diversions` 保留公告時段和完整站牌文字，包括與原站共用站碼的臨時替代站。公告可以包含未生效安排。實測資料沒有逐筆提供行車方向。兩個即時工具共用按路線及方向的 30 秒快取，改道公告按路線快取 6 小時。 [交通事務局巴士專頁](https://www.dsat.gov.mo/dsat/subpage.aspx?a_id=1610598965) · [快取設定](docs/architecture.md#快取)

資料集詳情、原始讀取、靜態巴士和停車場工具按 UUID 共用目錄詳情，預設保留一小時。一般 socket 逾時預設為 30 秒（`HTTP_SOCKET_TIMEOUT`），即時巴士及改道維持 8 秒。收到回應標頭後，若 15 秒內平均下載速度低於 16 KiB/s，符合重試條件的下載會在原有重試次數和時限內重新連線，從頭讀取。`HTTP_LOW_SPEED_LIMIT`（每秒位元組）和 `HTTP_LOW_SPEED_TIME`（秒）可調，速度下限設為 0 可停用。符合條件的上游讀取遇到暫時性錯誤或政府端點 HTTP 403 時，預設最多重試三次，依次等待 3、6、9 秒。較長的 Retry-After 優先。政府 API 閘道拒絕授權時，重試前會刷新授權。單個 HTTP 操作預設最多 90 秒，整次工具調用共用 120 秒。即時巴士查詢會保留成功的方向，失敗方向會回報 `upstream_error`。[重試及時限設定](docs/architecture.md#上游重試及時限)

## 原有 PoC 命令

```powershell
python search_datasets.py '車位'
python fetch_dataset.py ea50a770-cc35-47cc-a3ba-7f60092d4bc4
```

## 測試與驗收

本機回歸測試用 `uv run --locked python -m unittest discover -s tests`。另開 Codex 會話時，可分別用以下清單測試已登記的 MCP。

- [停車場搜尋測試題目](docs/parking-test-questions.md)
- [巴士路線搜尋測試題目](docs/bus-route-test-questions.md)
- [既有驗收紀錄](docs/mcp-acceptance-2026-12-26.md)

## 其他專案文件

- [目錄研究及搜尋實測](docs/research.md)
- [資料資源及讀取實測](docs/resource-access.md)
- [設計](docs/architecture.md) · [研究進度](docs/roadmap.md)
