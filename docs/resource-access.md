# 原始數據取得實測

2026-12-24 以無一戶通登入、無平台瀏覽器 cookie 的 HTTP 請求測試三個公開樣本。成功判準包括 HTTP 回應、實際格式及可解析的資料內容。

| 類型 | 樣本 | 憑證與實際結果 |
| --- | --- | --- |
| API | [入境旅客](https://data.gov.mo/Detail?id=3546225a-2a34-4645-b01e-6752aed03993) | 可免登入取得公開 `appCode`。呼叫資料端點須以 `Authorization: APPCODE <值>` 傳送。HTTP 200，JSON `success=true`，2024 年有 12 筆月度資料 |
| 檔案 | [澳門公共行政雜誌目錄](https://data.gov.mo/Detail?id=da97701e-3e56-42b7-a6a7-528b95fa8277) | 省略 `token` 或使用 `token=null` 都得到位元組相同的 `magazine.xlsx`。HTTP 200，168,340 bytes，可開啟工作簿及讀取 `Sheet1` 的 1,378 個工作表列 |
| 網址 | [實時天氣簡報](https://data.gov.mo/Detail?id=070f7d9b-f734-4269-841c-0859912a5b15) | 匿名解析出三個外部網址。直接 GET 中文版本，無需 token 或授權標頭。HTTP 200，`text/xml`，根元素為 `ActualWeatherBrief` |

## API

1. `GET https://api.data.gov.mo/datadir/detail/{datasetId}` 回傳 `data.apis[]` 和 `data.appCode`。本例的 `apiId` 為 `4428`。
2. `GET https://api.data.gov.mo/api/4428` 回傳調用地址、HTTP 方法、參數說明和範例。本例為 `POST https://dsec.apigateway.data.gov.mo/public/KeyIndicator/VisitorArrivals`。
3. 以 JSON 送出 `{"lang":"zh-MO","from_year":2024,"to_year":2024}`，並以 `Authorization: APPCODE <值>` 傳送第 1 步取得的 `appCode`。拿掉標頭重試相同查詢，閘道回傳 HTTP 400、`X-Ca-Error-Code: A400MA` 及缺少授權的訊息。

實際回應可以直接讀取 `value.values`。文件範例有一層以字串表示的 `data`，實測回應的 `value` 在最外層。紀錄的數值欄是字串。程式應按實際回應辨認結構，並檢查 `success`。API 請求語言使用 `zh-MO`，平台元資料語言使用 `TC`。[API 說明 JSON](https://api.data.gov.mo/api/4428) · [官方用戶幫助](https://data.gov.mo/Question)

## 檔案

從詳情的 `data.file[]` 取得 `fileId=870`、`suffix=xlsx` 和檔名。官網前端使用以下下載路徑。

```text
GET https://api.data.gov.mo/datadir/downloadSingleFile?fileId=870&dataDirId=da97701e-3e56-42b7-a6a7-528b95fa8277
```

列表標示 CSV，詳情的資源格式和實際內容均為 XLSX。辨識格式時以資源欄位、HTTP 標頭和實際檔案結構為依據，列表格式可用於搜尋。[官方數據集](https://data.gov.mo/Detail?id=da97701e-3e56-42b7-a6a7-528b95fa8277) · [官方詳情頁前端](https://data.gov.mo/3.async.js)

## 網址

`GET https://api.data.gov.mo/datadir/getdatadirurl?id={datasetId}` 回傳三個有各自 ID 的網址。單一資料集目錄 JSON 的 `url[]` 也列出同三個網址。此樣本的 `data.file[]` 和 `data.apis[]` 均空。選取中文資源後直接 GET，解析得到 `System` 和 `Custom` 兩個子節點。[官方網址清單](https://api.data.gov.mo/datadir/getdatadirurl?id=070f7d9b-f734-4269-841c-0859912a5b15) · [氣象局中文 XML](https://xml.dsmg.gov.mo/c_actual_brief.xml)

## 共用流程與 token 行為

三個樣本的 `GET /document/download/{datasetId}?isNeedFile=0&lang=TC` 都可省略 `token`。加上 `token=null` 時，同樣回傳 HTTP 200，JSON 附件逐字相同。此附件包含 `file`、`dataDir`、`url`。API 型樣本沒有 API 呼叫規格，仍需查詳情和 `/api/{apiId}`。原始檔案下載的 `token` 測試只覆蓋上述一筆公開檔案。

可共用 **UUID → 解析資源 → HTTP 取得 → 驗證及解析 → 回傳來源與取得日期**。解析資源時，按 API、檔案或網址決定調用地址、方法、請求參數和授權，之後共用 HTTP 傳輸、錯誤處理及格式檢查。

公開 API 的 `appCode` 可在需求發生時由平台詳情取得，避免寫入資料庫、程式碼或日誌。只將該值送到對應的資料 API 閘道。此次未測 `appCode` 有效期、輪換行為、請求頻率上限或需要一戶通登入的資源。[官方用戶幫助](https://data.gov.mo/Question) · [官方使用條款](https://data.gov.mo/UseClause)

## 最小 PoC

從專案根目錄執行 [fetch_dataset.py](../fetch_dataset.py)。需要 Python 3.9 或更新版本，使用標準函式庫。

```powershell
python fetch_dataset.py 3546225a-2a34-4645-b01e-6752aed03993
python fetch_dataset.py da97701e-3e56-42b7-a6a7-528b95fa8277
python fetch_dataset.py 070f7d9b-f734-4269-841c-0859912a5b15
```

| UUID 單獨輸入 | PoC 實測 |
| --- | --- |
| 入境旅客 | 自動選 API 並取得 `appCode`，HTTP 200，解析出 227 筆資料 |
| 澳門公共行政雜誌目錄 | 自動選檔案並匿名下載，HTTP 200，XLSX 168,340 bytes，工作表 `Sheet1` |
| 實時天氣簡報 | 自動選網址，HTTP 200，預設第一個網址為葡文，解析出 XML 根元素 `ActualWeatherBrief` |

同一 UUID 有多個提供方式時，預設按檔案、API、網址的順序選擇，每次取所選類型的一項資源。`--kind` 可指定提供方式，`--resource` 使用從 1 開始的官方清單位置。`--params` 接受 JSON 物件供資料 API 使用，`--output` 將原始位元組另存新檔。

```powershell
python fetch_dataset.py 3546225a-2a34-4645-b01e-6752aed03993 --params '{"lang":"zh-MO","from_year":2024,"to_year":2024}'
python fetch_dataset.py da97701e-3e56-42b7-a6a7-528b95fa8277 --output magazine.xlsx
python fetch_dataset.py 070f7d9b-f734-4269-841c-0859912a5b15 --kind url --resource 2
```

以上 PowerShell 7 命令已驗證年份篩選得到 12 筆、原始檔案大小與摘要一致，以及第二個網址的中文 XML 可解析。摘要包含來源和 UTC 取得時間。PoC 以單次 32 MiB 為上限，API 路徑支援 GET 查詢參數及 POST JSON，內容檢查已覆蓋本次取得的 JSON、XLSX 和 XML。

MCP `read_dataset` 共用以上取得流程，將原始內容轉為具分頁上限的記錄，並回傳統計週期、單位和來源。`get_dataset_info` 提供資源和 API 參數。兩種命令列 PoC 仍可直接執行。[MCP 啟動與用法](../README_CN.md)

## 巴士工作簿及路線 ZIP

- 「公共巴士站總數」的 XLSX 以空白列開頭。跳過空白列後，欄名為 `year`、`item`、`subitem`、`amount`、`month`。MCP 以 `where: {"year":2026,"month":3}` 取得 `amount: 450`。[公共巴士站總數](https://data.gov.mo/Detail?id=08767a5c-3550-481d-b0d7-e72c55098f63)
- 「巴士路線資料」的 ZIP 中有 `BUS_ROUTE_SEQ.xls`、`BUS_POLE.dbf` 及其他資料表。檔名唯一時可直接用作 `archive_member`，重名時使用完整路徑。站點屬性依同名 `.cpg` 解碼，這份官方樣本使用 UTF-8。
- 經專案 MCP 搜尋後讀取兩張表。1 號線有 212 筆站點及路段資料，依 `ROUTE_ID` 和 `DIRECTION` 分組，保留有 `POLE_ID` 的列並按數字 `SEQ` 排序。與站點表核對 `POLE_ID` 及 `SID` 後，關閘往媽閣有 16 站，媽閣往關閘有 13 站。目錄最後更新為 2026-12-15。[巴士路線資料](https://data.gov.mo/Detail?id=e7b2e84d-3333-42f0-b676-64ce95306f0d)
- 2026-12-29 核對 `ExportShapeFile20261211`。WebServices 版 `BUS_STOP.dbf` 及 `BUS_POLE.shp` 均覆蓋全部 612 個有站序的站牌，DSCC 版 `BUS_STOP.dbf` 有 459 筆。三份投影檔的澳門方格網參數一致。以 `find_bus_stops` 查 `22.200277, 113.538819` 附近 300 米得到七個站牌，最近為白鴿巢總站 `M124_1`（124.83 米直線距離）。將此站牌傳給 `find_bus_routes`，獲得 17 號線直達 `M121_1`，並命中同一份擷取於 04:02:25 UTC 的索引。[巴士路線資料](https://data.gov.mo/Detail?id=e7b2e84d-3333-42f0-b676-64ce95306f0d)
- 2027-01-01 核對 `ExportShapeFile20270101`。ZIP 沒有 `BUS_STOP.dbf`。`BUS_POLE.shp` 及配套屬性和投影檔覆蓋站序所引用的 613 個站牌，可建立 117 組路線及方向。以同一組澳門半島座標查詢，最近仍為 `M124_1`，按該版幾何計得 124.78 米。[巴士路線資料](https://data.gov.mo/Detail?id=e7b2e84d-3333-42f0-b676-64ce95306f0d)

## Phase 3 快取驗證

2026-12-28 01:11 澳門時間，以本機 STDIO 初始化並列出七個工具，再向政府端點呼叫資料工具。重複的搜尋及詳情查詢命中快取。車位 XML 的第二頁沿用第一頁的 `retrieved_at`（2026-12-27 17:11:10 UTC），回傳不同記錄。附近停車場再次查詢時，兩份來源均命中快取，其中一筆車位的原始觀察時間為 01:10:18 澳門時間。原有搜尋及擷取 CLI 亦成功讀取官方目錄和根元素為 `CarPark` 的 XML。[停車場資料](https://data.gov.mo/Detail?id=ac55c2f1-780a-4dc8-875f-851b2203b706) · [車位資料](https://data.gov.mo/Detail?id=ea50a770-cc35-47cc-a3ba-7f60092d4bc4)

先查 1 號線站序，再查相鄰站牌的直達行程，兩個工具共用擷取於 2026-12-27 17:11:11 UTC 的索引。官方目錄時間為 2026-12-15 01:00:04，資料範圍為靜態站序。[巴士路線資料](https://data.gov.mo/Detail?id=e7b2e84d-3333-42f0-b676-64ce95306f0d)
