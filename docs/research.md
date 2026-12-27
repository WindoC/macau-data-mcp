# 澳門政府開放數據目錄研究

觀察日期為 2026-12-24。研究範圍是公開資料集的發現、篩選及元資料取得。

## 目錄內容

公開列表回傳 1,401 個資料集 UUID，分布於 44 個不同的 `deptId`。側欄有 16 個頂層分類和 8 個格式選項。公共交通、體育及公共安全及出入境有可展開的子分類。列表可按關鍵字、分類、提供部門、提供方式或格式篩選，並按名稱、更新日期、發佈日期、下載次數或瀏覽次數排序。[官方數據集列表](https://data.gov.mo/Datasets)

| 指標 | 數量 |
| --- | ---: |
| API | 462 |
| 檔案 | 964 |
| 網址 | 25 |
| 有多種提供方式 | 44 |
| `theme` 有多個分類 | 81 |
| `openType` 為 `0` | 1,395 |
| `openType` 為 `1` | 6 |

格式側欄顯示 CSV 148、JSON 459、XLS 267、XLSX 720、XML 60、RDF 1、SHAPEFILE 1、GEOJSON 1。分類、格式和提供方式均可重疊，應以 UUID 或搜尋回應的 `total` 計算資料集數量。匿名目錄會列出具不同開放條件的項目。官方說明指完全開放可免登入取得，登記開放則需一戶通。[官方用戶幫助](https://data.gov.mo/Question)

## 搜尋介面

網站前端以 `POST https://api.data.gov.mo/datadir/search` 傳送 JSON。直接以 GET 開啟回傳 HTTP 405。匿名 POST 傳送 `lang: TC` 標頭即可取得 HTTP 200 和 `code: 0`。下面的 PowerShell 請求可重現第一頁。

```powershell
$query = @{
    page = 1
    rows = 10
    sortBy = 'hot'
    orderBy = ''
    key = ''
    categoryId = ''
    deptId = ''
    dataFormat = ''
    fileType = ''
    api = $false
    file = $false
    url = $false
}
$result = Invoke-RestMethod `
    -Uri 'https://api.data.gov.mo/datadir/search' `
    -Method Post -Headers @{ lang = 'TC' } `
    -ContentType 'application/json; charset=utf-8' `
    -Body ($query | ConvertTo-Json -Compress)
$result.data | Select-Object page, rows, total, pageTotal
```

回應的 `data` 包含 `page`、`rows`、`total`、`pageTotal` 和 `items`。瀏覽器每頁 10 筆，第一頁和第二頁各 10 筆，第 141 頁 1 筆。直接 API 測試中，`page=0` 回到第一頁。`rows=100` 讀完 15 頁，以及單次請求 `rows=1500`，兩次各取得 1,401 筆且各有 1,401 個有效格式的不同 UUID。這是單次觀察的結果，服務端上限和長期存取限制仍待確認。

瀏覽器及直接 API 均重現 `key=餐廳` 取得 7 筆、加 `api=true` 取得 3 筆、再加 `dataFormat=XML` 取得 1 筆。結果包括標題未列出「餐廳」但摘要有該詞的項目。直接 API 測得 `deptId=6` 回傳 49 筆，與列表顯示的旅遊局數量一致。前端會以逗號串接複選分類、部門和格式，把 `api`、`file`、`url` 獨立傳送。各維度內的複選規則仍待驗證。

| 元資料 | 觀察到的結構 |
| --- | --- |
| 識別 | `id` 為 UUID，詳情頁為 `/Detail?id={id}` |
| 名稱和摘要 | `name`、`description` 以 `☯` 分隔四個語言欄位，樣本次序為繁中、簡中、葡文、英文。樣本含空白及 `-` |
| 部門和分類 | `deptId` 為數字，`deptName` 為逗號分隔的多語字串，`theme` 為陣列 |
| 提供方式 | `isApi`、`isFile`、`isUrl` 為獨立旗標，另有 `usage` 陣列 |
| 格式 | `dataFormat` 是字串，可含多值，例如 `SHAPEFILE,XLS` |
| 時間 | `updateTime` 和 `publishTime` 至秒，樣本字串未附時區。`frequency` 為代碼，`updateFrequency` 在部分記錄為空 |
| 欄位及聯絡資料 | 樣本可見 `dataDirField=null`、`mainField` 含 `undefined`，以及部門名出現在電話欄的情況 |

側欄從 `/datadir/catedepts`、`/homepage/filetype`、`/homepage/usetypecnt` 和 `/homepage/datatypecnt` 載入資料。這些路徑來自瀏覽器觀察，回應結構待另行驗證。[官方列表](https://data.gov.mo/Datasets) · [官方前端程式](https://data.gov.mo/index.js?v=3.31)

### 搜尋 PoC

Agent 可以匯入 `search_datasets`，也可以執行同名腳本。回應保留官方排序及分頁資訊，包含可直接交給 `fetch_dataset.py` 的資料集 UUID。支援提供方式、分類 ID、部門 ID 及格式篩選。

```powershell
python search_datasets.py '停車場' --kind api --format XML
python search_datasets.py '車位'
```

以「氹仔邊度仲有位泊車？」測試，整句搜尋為 0 筆。拆成 `停車場` 和 `車位` 後分別有 6 筆及 7 筆。從結果選取「停車場資料」和「停車場車位資訊」，將兩個 UUID 交給讀取 PoC。兩份回應均為 XML，可按 `CP_ID` 和 `ID` 合併。用基本資料的 `zone_C` 篩出氹仔，再以發布狀態及 `Car_CNT` 篩出有汽車空位的停車場。

2026-12-24 17:47 澳門時間的快照有 12 筆氹仔基本資料。11 筆回報有汽車空位，1 筆的汽車車位欄位為空。整句拆詞、挑選資料集和跨資料集合併由 Agent 在本次實測執行。搜尋函式接受關鍵字並回傳候選資料集。[停車場基本資料](https://data.gov.mo/Detail?id=ac55c2f1-780a-4dc8-875f-851b2203b706) · [停車場車位資訊](https://data.gov.mo/Detail?id=ea50a770-cc35-47cc-a3ba-7f60092d4bc4)

### 數據口徑與來源

- `常住人口` 和 `外地工` 在目錄均為 0 筆。`本地人口` 找到年度系列，但定義與人口普查的常住人口不同。`外地僱員` 找到勞工局 API，其中按行業的資料須指定年份和月份。以 2026 年 9 月的三類人數加總得 184,534，與當季官方報告一致。[本地人口資料集](https://data.gov.mo/Detail?id=2828f4ac-bce6-42ab-acac-243a95b5cbad) · [2021 人口普查](https://www.dsec.gov.mo/getAttachment/b9cf8539-4731-48a9-8319-116d761ea03a/C_CEN_PUB_2021_Y.aspx#page=47) · [勞工局季報](https://www.dsal.gov.mo/download/pdf/statistic/nrworker/A5/A5_2026_09.pdf)
- 2016 至 2025 年，月工作收入中位數與名義 GDP 的 API 各回傳 40 筆季度記錄，人均 GDP 回傳 10 筆年度記錄。名義 GDP 可按完整年度加總四季，季度的原始精度可能造成尾差。全年月工作收入中位數須取自統計局全年數字。MCP 保留 API 的原始週期與單位，讓 Agent 決定如何引用和計算。[收入資料集](https://data.gov.mo/Detail?id=00d591b9-781c-4583-a440-896e9e89d9fc) · [GDP 資料集](https://data.gov.mo/Detail?id=08d5d237-ea56-46f4-9336-1597512f9ef9) · [人均 GDP 資料集](https://data.gov.mo/Detail?id=89e1c669-18e3-4929-942f-94b691f55817) · [2026 澳門年鑑](https://yearbook.gcs.gov.mo/yearbook_pdf/2026/myb2026c.pdf#page=189)

## 詳情、匯出和原始資源

[原始數據取得實測](resource-access.md) 記錄後續對 API、檔案及網址的匿名調用與 token 比較。

- 匿名 `GET https://api.data.gov.mo/datadir/detail/{id}` 在五個樣本均回傳 HTTP 200 和 `code: 0`。可取得 `info`、`mainField`、`dataDirField`、`file[]` 和 `apis[]`。檔案物件有 `fileId`、`fileName`、`suffix`、`openName`，API 物件有 `apiId`、`apiName`、`openName`。網址型樣本的兩個資源陣列皆空，其外部網址須沿另一流程取得。[樣本記錄](sample-datasets.md)
- 官網的「下載結果清單」及導覽的「下載數據目錄」都指向 `/datadir/search/download`。篩選匯出及完整匯出均以匿名 GET 取得 HTTP 200 和 `.xlsx` 附件。完整工作表有 1,402 行，包含 1 行標題及 1,401 行資料。28 欄包括 UUID、四語名稱及摘要、分類及部門、開放條件、格式、目錄 API 和更新頻率。匯出表沒有 API、檔案和網址的獨立旗標。完整匯出採用 `page=0&rows=10&sortBy=name&orderBy=asc&file=false&api=false&url=false&categoryId=&deptId=&fileType=&key=&lang=TC`。[官方用戶幫助](https://data.gov.mo/Question) · [官方前端程式](https://data.gov.mo/index.js?v=3.31)
- 詳情頁的「目錄 API」為 `/document/download/{id}?token=…&isNeedFile=0&lang=TC`。在完整 XLSX 中，`.gov.mo域名登記資料` 的連結標示 `token=null`。實測該公開連結回傳 HTTP 200 和 JSON 附件，包含 `file`、`dataDir`、`url`，其中 `file` 有檔案名稱、大小、開放名稱和最後更新時間。此結果適用於已測樣本。其他樣本的 token 條件和有效期仍待查證。資料 API 依個別資源的調用地址及請求頭。餐廳資料的詳情頁列為完全開放，其 API 區塊顯示維護中及登記開放，須分別保存資料集與資源的開放條件。[域名登記資料](https://data.gov.mo/Detail?id=23c7c249-405e-4aec-9e8e-6fa7d05d2fe3) · [餐廳資料](https://data.gov.mo/Detail?id=8b759bf6-3458-4f8c-be22-2de3638f4ed6) · [官方用戶幫助](https://data.gov.mo/Question)
- 官網要求在使用或傳播其數據時標註來源和取得日期。未確認網站的請求頻率上限。[官方使用條款](https://data.gov.mo/UseClause)
