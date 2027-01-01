# Macau Data MCP

## 專案工作方式

- 使用內建編輯工具修改檔案。網絡查詢保持唯讀。以 `uv sync --locked` 安裝 Python 3.12 以上的專案依賴，變更依賴時一起更新 `uv.lock`。
- `search_datasets.py` 和 `fetch_dataset.py` 是既有命令列入口。MCP server 在 `macau_data_mcp.py`，共用目錄請求和資源解析。`dataset_records.py` 解析原始回應及產生具上限的記錄頁，`bus_routes.py` 處理巴士站牌索引和路線計算。
- 公開 MCP 由 FastMCP Gateway 提供。遠端客戶端使用 Streamable HTTP，無需驗證。 [公開 MCP 端點](https://macau-data-mcp.fastmcp.app/mcp)
- 後續改動先開工作分支，在分支上修改及驗證，待正式發佈時再合併到 `master`。FastMCP Gateway 會在推送 `master` 時重建。純文檔改動可留在文件分支，隨下一次正式發佈一起合併。
- 新增資料集時，優先使用官方 UUID、資源識別碼和欄位資料。Agent 負責理解地名、核對輸入和解釋結果。交通工具以程式計算已支援的資料合併、距離、站序、轉乘及排序。
- 變更工具時驗證 MCP `initialize`、工具清單、實際調用及原命令列入口。涉及原始 API 時，至少檢查一個對應真實樣本，並記下異常或口徑限制。
- 變更快取時以 STDIO 和 Streamable HTTP 驗證命中、原始擷取時間、不同上游參數隔離及載入失敗後重試。若調整預設 TTL 或快取欄位，一併更新架構文件與 `how_to`。[快取設定](docs/architecture.md#快取)
- 重跑交通驗收可各自開啟新會話，先確認工具清單，再以 MCP 逐題執行並記錄來源、資料版本或快照時間。[停車場測試題目](docs/parking-test-questions.md) · [巴士路線測試題目](docs/bus-route-test-questions.md)
- MCP 內的 `how_to()` 提供工具總覽，`how_to(tool="工具名稱")` 提供個別工具的參數、範例、回傳內容及限制。工具介面或資料口徑有變時，一併更新使用指引。

## 代碼更新及發佈

1. 每次改動使用者可見的行為，檢查 `README.md`、`README_CN.md`、相關 `docs/`、`how_to` 和 `site/`，更新受影響的用法、預設值及限制。一般安裝範例使用不指定套件版本的 PyPI 指令，文件連到持續更新的頁面。指定版本的重現步驟和相容性說明可保留版本號。
2. 準備發佈時，對齊 `pyproject.toml`、`uv.lock`、MCP 伺服器和 `server.json` 內的伺服器及 PyPI 套件版本。保留英文 README 的 `mcp-name` 標記。執行 `uv sync --locked`、測試及 `uv build --no-sources`，再於專案目錄外驗證 wheel 可安裝和啟動。
3. 發佈 PR 合併後，在 `master` 執行 **Publish to PyPI** 並勾選 `publish`。確認 PyPI 上的新版本可以安裝、啟動及列出預期工具，再在 `master` 執行 **Publish to MCP Registry**，核對 STDIO 的套件版本和公開 Streamable HTTP 端點。[PyPI 工作流程](.github/workflows/publish-pypi.yml) · [MCP Registry 工作流程](.github/workflows/publish-mcp.yml)
4. 確認 PyPI 和 MCP Registry 的版本後，在 GitHub 建立同版本的 **Release**。使用 `v<版本>` 標籤，指向已合併至 `master` 並用來發佈套件的提交。發佈說明列出使用者可見的改動、必要的升級或相容性資訊，以及對應的 PR 或 issue。發佈後核對 Release 頁面、標籤和提交。[GitHub Releases](https://github.com/WindoC/macau-data-mcp/releases)

## 搜尋、取數及回答

- 以簡短的官方名詞搜尋。整句或俗稱無結果時，試同義詞，例如 `外地工` → `外地僱員`、`泊車` → `停車場`、`空位` → `車位`。保留平台 UUID 及來源。
- 先核對統計涵蓋範圍、部門、更新頻率、資源格式及必填參數。資源格式以實際回應為準。檔案、API 和網址可同屬一個資料集。
- 回答問題時保留每個數字的參考期、單位和來源。平台的更新時間、原始記錄時間和實際擷取時間各有用途。只有季度中位數時，向官方年度刊物查全年中位數。加總 GDP 季度流量前確認年份完整、價格口徑和單位一致，並交代四捨五入差異。
- 「常住人口」依居住時間定義，「本地人口」和「外地僱員」各有不同口徑。定義、區域或期間未對齊時分開列數字。平台無對應統計時可查官方刊物，並標明數值從何處取得。
- 合併資料先確認識別碼和粒度。例如停車場 `CP_ID` 與車位 `ID`。保留空欄、零值和暫停發布的區別。即時資料要標明來源記錄時間及擷取時間。跨頁時核對 `retrieved_at`，快取過期、淘汰或切換程序後可能取得另一份快照。
- MCP 保持唯讀。公開 API 的 `APPCODE` 只在記憶體按需取得，只傳送到對應的政府 API 閘道。避免將憑證、樣本 token、原始授權欄位或工作環境秘密寫入工具結果、日誌或文檔。公開使用資料時標明官方來源和取得日期。

## 交通工具

- 附近停車場用 `find_parking`。按停車場座標的直線距離列場，保留各類空位、零值、未報及暫停發布狀態。車輛入口取官方文字欄，車位時間取原始記錄。用 `read_dataset` 核對原始資料時，跟 `next_offset` 讀完所需頁數。
- 用已核對的 WGS84 經緯度呼叫 `find_bus_stops` 查附近站牌。按直線距離列出站牌及經停路線，保留同名的不同站牌。規劃行程時，可把兩端回傳的完整站牌 `code` 清單傳給 `find_bus_routes` 的 `from_stop` 和 `to_stop`。使用實際上落車站牌的 `code` 回查定位點的直線距離，保留官方來源並核對各次呼叫的擷取時間。
- 巴士直達及轉車用 `find_bus_routes`，完整路線站序用 `get_bus_route_stops`。站序以 `BUS_ROUTE_SEQ.xls` 的 `ROUTE_ID`、`DIRECTION` 及數字 `SEQ` 為準。只計有 `POLE_ID` 的站點，用同一 ZIP 的 `BUS_POLE.dbf` 對站名和站牌。站牌座標優先使用 WebServices 版 `BUS_STOP.dbf`，該表缺漏或不存在時使用 `BUS_POLE.shp`。
- 可按用戶接受的範圍設定 `access_radius_m` 和 `egress_radius_m`，用澳門方格網查附近上落車站牌。距離是站牌之間的直線距離。轉車目前只接駁相同 `POLE_ID`。每程列出實際上落車站牌，有多個可行方案時列出多個。乘客方向使用 `display_label`，A／B／C 保留在資料欄。
- 對外核對巴士路線、站牌及臨時改道時，只使用交通事務局巴士專頁及該頁連到的官方資料。清楚區分 ZIP 站序、即時班次和適用日期內的改道措施。[交通事務局巴士專頁](https://www.dsat.gov.mo/dsat/subpage.aspx?a_id=1610598965)
