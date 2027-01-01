# Macau Data MCP

<!-- mcp-name: io.github.WindoC/macau-data-mcp -->

[繁體中文](https://github.com/WindoC/macau-data-mcp/blob/master/README_CN.md) · [Project website](https://windoc.github.io/macau-data-mcp/en/) · [Official MCP Registry](https://registry.modelcontextprotocol.io/?q=macau-data-mcp)

Macau Data MCP lets agents search Macau government open data, check what datasets cover, and read source records as needed. It follows the FastMCP tool and agent guidance approach used by `macau-law-mcp`. Data comes from the government portal and the Macau government sources listed in its datasets.

| MCP tool | Purpose |
| --- | --- |
| `how_to` | Get an overview or specify `tool` to see its parameters, examples, output, and limitations |
| `search_datasets` | Search the official catalogue by keyword and filters to get dataset UUIDs, summaries, government departments, and formats |
| `get_dataset_info` | Inspect dataset definitions, fields, and resources, including the HTTP method and parameters for the selected API |
| `read_dataset` | Read JSON, XML, Excel, or UTF-8 CSV by UUID, list readable tables in ZIP archives, and read Shapefile DBF attributes |
| `find_parking` | List nearby public car parks by distance, with vacancies by vehicle type, reporting status, vehicle entrances, and vacancy update times |
| `find_bus_stops` | Find nearby bus stop poles and the routes serving them from WGS84 coordinates |
| `find_bus_routes` | Find direct journeys and transfers at the same stop pole using stop names or pole codes |
| `get_bus_route_stops` | List the full stop sequence, pole codes, and Macau Grid coordinates by route and direction |
| `get_bus_live_positions` | Show the stations associated with reported buses by route and direction, with license plates and vehicle sizes |
| `get_bus_arrivals` | Find approaching buses for an exact stop pole and distinguish vehicles already at the stop or reported departed |
| `get_bus_diversions` | List official works and diversion notices by route, with effective periods, suspended stops, and alternatives |

## Connect to the hosted server

For a client that supports remote Streamable HTTP, use this MCP server URL and select **No authentication** if prompted. [FastMCP Gateway endpoint](https://macau-data-mcp.fastmcp.app/mcp)

```text
https://macau-data-mcp.fastmcp.app/mcp
```

## Install from PyPI

After installing `uv`, use the commands below to install the package from PyPI and start the STDIO server. `uv` obtains Python 3.12 and package dependencies as needed. You do not need to supply an API key. Queries require access to Macau government data sources. [Install uv](https://docs.astral.sh/uv/getting-started/installation/) · [PyPI package](https://pypi.org/project/macau-data-mcp/)

```powershell
uvx --python 3.12 macau-data-mcp
```

If you previously registered `macau-data` using the GitHub Release, you can remove that registration before switching to the PyPI version.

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

## Install from a GitHub Release

Install `uv` and Git. To install a specific GitHub release over STDIO, replace `RELEASE_TAG` in the command with the tag you select on GitHub, including its `v` prefix. The first installation requires access to GitHub and PyPI. Queries require access to Macau government data sources. [Install uv](https://docs.astral.sh/uv/getting-started/installation/) · [GitHub Releases](https://github.com/WindoC/macau-data-mcp/releases)

### Codex

```powershell
codex mcp add macau-data -- uvx --python 3.12 --from git+https://github.com/WindoC/macau-data-mcp@RELEASE_TAG macau-data-mcp
codex mcp get macau-data
```

Open a new Codex session to use the server. [Codex MCP configuration](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)

### Claude Code

```powershell
claude mcp add --transport stdio --scope user macau-data -- uvx --python 3.12 --from git+https://github.com/WindoC/macau-data-mcp@RELEASE_TAG macau-data-mcp
claude mcp get macau-data
```

In Claude Code, enter `/mcp` to check the connection. In either client, try asking, “Use Macau Data MCP to search for ‘停車場’ and list the name and source of the first dataset.” [Claude Code MCP configuration](https://code.claude.com/docs/en/mcp)

## Run locally from source

Use Python 3.12 or later and `uv`. Run these commands from the repository root.

```powershell
uv sync --locked
uv run --locked macau-data-mcp --transport stdio
```

The repository includes a Codex project configuration that starts `macau-data` over STDIO when you open a new trusted Codex session in this project. Run `codex mcp get macau-data` from the repository root to check the configuration. [`.codex/config.toml`](https://github.com/WindoC/macau-data-mcp/blob/master/.codex/config.toml) · [Codex project settings](https://developers.openai.com/zh-Hans/docs/config-file/config-basic)

For clients that support `mcpServers`, use the example below and replace `<PROJECT_DIR>` with the absolute path to the repository root.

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

For local Streamable HTTP testing, start the endpoint at `http://127.0.0.1:8000/mcp`.

```powershell
uv run --locked macau-data-mcp --transport http --port 8000
```

The HTTP launcher binds to the loopback interface for local development and testing. For external deployments, configure HTTPS, authentication, and rate limiting. [FastMCP transports](https://gofastmcp.com/docs/getting-started/quickstart)

## Example queries for agents

- **How do I use these tools?** Call `how_to()` for an overview. Pass a tool name such as `{"tool":"find_bus_routes"}` for details and ready-to-use examples.
- **Is there parking near Rua do Cunha?** Call `find_parking` with `{"place":"官也街"}`. You can also pass `{"place":"氹仔客運碼頭"}` for the Taipa Ferry Terminal or provide the `latitude` and `longitude` of your current location or destination. To get raw records for all of Taipa, use `read_dataset` to filter car park records by `zone_C`, read all vacancy records, and join them on the respective `CP_ID` and `ID` fields.
- **How can I plan a bus trip between two map pins?** Call `find_bus_stops` for each pin, then pass each list of returned `code` values to `find_bus_routes` as `from_stop` and `to_stop`. See `how_to(tool="find_bus_routes")` for the complete three-call example.
- **Which buses go from Border Gate to Barra besides route 1?** Call `find_bus_routes` with `{"from_stop":"關閘","to_stop":"媽閣","exclude_routes":["1"],"max_transfers":0}`. Omit `max_transfers` to allow up to two transfers. Use a pole code such as `M1_2` to specify a boarding point.
- **Which stops does route 1 serve from Barra back to Border Gate?** Call `get_bus_route_stops` with `{"route_no":"1","direction":"B"}`. Omit the direction to get separate stop sequences by route ID and direction.
- **Where are the buses on route 102?** Call `get_bus_live_positions` with `{"route_no":"102"}` for both directions. To select one DSAT API direction, pass `"direction":0` or `"direction":1` and read the returned `display_label` where a ZIP direction is matched.
- **Which buses are approaching Sea-Side Street?** Call `get_bus_arrivals` with `{"stop_code":"M127_1","limit":2}`. Pass `route_no` to check one route. Use `vehicles` for approaching buses and `busPlate` to identify each vehicle.
- **Are there any diversions on route 26A?** Call `get_bus_diversions` with `{"route_no":"26A"}` and check the published period against the planned trip time.
- **What are Macau's total population, usual resident population, and non-resident worker count?** Search using the official term for each measure and check its statistical definition and reference period. Some Labour Affairs Bureau APIs require `year` and `month`, for example `{"year":"2026","month":"09"}`. Consult official publications for census indicators that the catalogue does not contain.
- **How have employment earnings, GDP, and GDP per capita changed over ten years?** Use `params: {"lang":"zh-MO","from_year":2016,"to_year":2025}` for the annual range and check `series.periodType` and `series.unit` in the response. Sum quarterly GDP within a year when the figures use a consistent statistical basis. Use official annual figures for median employment earnings.

`read_dataset` defaults to the first available file, API, or URL resource, in that order. Use `kind` and the one-based `resource` number to select a resource. `where` matches the original field names exactly. Pages default to 25 records and are capped at 200 records and 96 KiB of record content. Use `next_offset` to continue. The raw response is capped at 32 MiB. Pages and local filters share a cached snapshot for the same dataset, resource selector and upstream parameters. Compare `retrieved_at` across pages if snapshot consistency matters.

`find_parking` defaults to the three nearest car parks within 2 km in a straight line. Adjust `radius_m` and `limit` as needed. The tool caches the full car park and vacancy datasets separately, joins them by ID, and sorts the results by straight-line distance to each car park's published coordinates. Car parks with zero vacancies can appear in the results. `updated_at` is the vacancy record time in Macau local time. [Car park dataset](https://data.gov.mo/Detail?id=ac55c2f1-780a-4dc8-875f-851b2203b706) · [Vacancy dataset](https://data.gov.mo/Detail?id=ea50a770-cc35-47cc-a3ba-7f60092d4bc4)

`space_type` defaults to `any`, which includes car parks with unreported counts or suspended reporting. You can select `car` (the source's car field), `light_car` (sites with light-vehicle pricing information), `motorcycle`, `electric_car`, `electric_motorcycle`, or `accessible`. For example, `{"place":"氹仔客運碼頭","space_type":"motorcycle"}` lists car parks near the Taipa Ferry Terminal that report motorcycle vacancies, including reported counts of zero. Each result's `available_spaces_by_type` lists counts for five categories. `0` means zero vacancies and `null` means no published count is available. For a selected category, `available_spaces` shows its count. With `any`, `available_spaces` is `null` and the counts are listed separately by category.

`availability_status` distinguishes car parks with vacancies (`available`), car parks whose reported counts are all zero (`no_reported_vacancies`), unavailable counts (`unknown`), and suspended reporting (`suspended`). With suspended reporting, counts for every category are `null`. `parking_within_radius` is the total number of car parks after filtering and before applying `limit`. `available_within_radius` is the number of those car parks with available spaces. The public vacancy API has no separate heavy-vehicle vacancy field. [Vacancy field definitions](https://data.gov.mo/Detail?id=ea50a770-cc35-47cc-a3ba-7f60092d4bc4)

Supported place names currently include Rua do Cunha and the Taipa Ferry Terminal, along with their common aliases. Their coordinates were checked against public maps from the Macao Government Tourism Office. For other places, provide verified coordinates. The Land and Urban Construction Bureau also offers a geographic information API for street and point-of-interest searches. Its endpoint and security token require an application. [Rua do Cunha](https://www.macaotourism.gov.mo/zh-hant/sightseeing/other-attractions/rua-do-cunha) · [Border checkpoints](https://www.macaotourism.gov.mo/zh-hant/travelessential/before-you-travel/ports-of-entry) · [Geographic information API application](https://www.dscc.gov.mo/files/applicationForm/MAPAPI_CHT.pdf)

For Excel files, the first non-empty row is the header. Use `sheet` to select a worksheet. ZIP archives return a paginated `members` list. Pass the full path or a unique filename from that list as `archive_member`. Supported tables inside ZIP archives include XLS, XLSX, UTF-8 CSV, and DBF. The whole archive is capped at 128 MiB after extraction. You can query Shapefile attributes for stops and road segments through the DBF file. Geometry and coordinate transformations are currently unsupported.

This version can read government HTTPS resources that do not require a portal login. Source licensing, fields, and statistical definitions vary by dataset.

## Data freshness

The server caches search results, raw resources and parking availability for 10 minutes by default. Dataset info lasts 1 hour, the shared static bus index and diversion notices 6 hours, and parking details 24 hours. Both live bus tools share a 30-second cache per route and API direction. A cache hit preserves the original `retrieved_at`. Report parking availability using the record's `updated_at` in Macau time. [Cache configuration](https://github.com/WindoC/macau-data-mcp/blob/master/docs/architecture.md#快取)

For the bus route dataset, `read_dataset` with `kind="file"`, `resource=1` and no `params` shares the raw ZIP cache used to build the static bus index in the same server process.

For both parking datasets, use `read_dataset` with `kind="api"`, `resource=1` and no `params` to share the validated API snapshot with `find_parking` in the same process. Raw reads keep the 10-minute default TTL. When a raw read refreshes the snapshot, `find_parking` can use the refreshed data immediately.

Dataset inspection, raw reads, static bus tools and parking tools share catalogue details by dataset UUID for one hour by default. The default socket timeout is 30 seconds (`HTTP_SOCKET_TIMEOUT`). Live bus and diversion requests keep their 8-second timeout. After headers arrive, eligible downloads averaging below 16 KiB/s over a 15-second window restart from the beginning within the existing retry budget. Set `HTTP_LOW_SPEED_LIMIT` (bytes/s) and `HTTP_LOW_SPEED_TIME` (seconds) to tune detection. A limit of 0 disables it. Eligible reads retry transient failures and government HTTP 403 responses up to three times, waiting 3, 6 and 9 seconds by default. A longer Retry-After takes precedence. API gateway authorization is refreshed before retrying a rejected read. Retries stay within the default 90-second HTTP operation and shared 120-second tool budgets. Live bus queries retain successful directions and report `upstream_error` for directions that fail. [Retry and timeout settings](https://github.com/WindoC/macau-data-mcp/blob/master/docs/architecture.md#上游重試及時限)

## Bus route search proof of concept

The bus tools share a cached stop sequence and pole index built from the same official ZIP archive. `BUS_ROUTE_SEQ.xls` supplies the stop sequence. The tool groups rows by `ROUTE_ID` and `DIRECTION`, sorts by numeric `SEQ`, and uses rows that have a `POLE_ID`. It joins on `POLE_ID` to get stop names and poles from `BUS_POLE.dbf`. Macau Grid X/Y coordinates come from the WebServices `BUS_STOP.dbf` when available, with `BUS_POLE.shp` supplying missing coordinates or serving as the sole coordinate source in newer archives. [Bus route dataset](https://data.gov.mo/Detail?id=e7b2e84d-3333-42f0-b676-64ce95306f0d)

`find_bus_stops` requires WGS84 latitude and longitude. It defaults to the nearest 10 poles within an inclusive 500 m radius. Set `radius_m` from 1 to 10,000 m and `limit` from 1 to 20. Each result includes the official name, alias, full pole `code`, `pole_id`, coordinates, straight-line distance and static route numbers. Poles with the same name appear separately. Check `poles_without_coordinates` for missing coverage. Distances describe proximity to each pole and the results give no walking directions or arrival estimates.

`find_bus_routes` first looks for an exact stop name or code. If there is no exact match, it searches by the start of the stop name and lists the poles that matched. On each leg, the boarding stop must precede the alighting stop. For circular routes, the search uses the sequence available in the official data. Transfers in this proof of concept use the same `POLE_ID`. Walking between poles, resolving arbitrary places, service schedules, and wait times require additional data. Results include the ZIP members used, the portal update time, and the retrieval time.

Each endpoint also accepts a list of 1–20 full pole codes, for example `{"from_stop":["M124_1","M127_1"],"to_stop":"M118_1"}`. Duplicate poles are searched once, and unknown codes produce a parameter error. With the default radii of 0, the listed poles are the only candidates. For each journey, look up its boarding and alighting codes in the discovery results to report straight-line distances from the original map pins.

Use each leg's `display_label` for passengers, for example “Route 50 towards Coloane Village” (「50 號往路環市區」). `route_no` retains the public route number, and `direction` retains the A/B/C code for checking the data. The tool determines passenger-facing directions from official route names and stop sequences. For a circular route with a uniquely identifiable turnaround stop, it shows separate directions before and after that stop. If it cannot determine the passenger-facing direction, `display_label` shows only the route number and `passenger_direction` is `null`. The default limit is five distinct journeys, which can include both direct trips and transfers. Set `max_transfers=0` for direct trips only.

If passengers can walk to a different pole, pass `access_radius_m` or `egress_radius_m`, for example `{"from_stop":"M67_1","to_stop":"T320_1","access_radius_m":250}`. Set each radius independently. Both default to 0. The tool uses Macau Grid coordinates to calculate straight-line distances between candidate poles and the poles originally matched. It sorts by number of transfers, total straight-line distance at both ends, and number of stops travelled. The result's `access` and `egress` each include a reference pole and a straight-line distance. Verify actual walking routes and times separately. To check routes, poles, or temporary diversions externally, use the Transport Bureau's bus page and the official sources it links to. [Transport Bureau bus page](https://www.dsat.gov.mo/dsat/subpage.aspx?a_id=1610598965)

## Live buses and diversions

`get_bus_live_positions` preserves the source station code and station order, including repeated stops on circular routes. The DSAT API direction is `0` or `1`. The matched ZIP direction, when available, is `A`, `B` or `C`. `station_state` describes where DSAT reported the vehicle relative to its station row. The response gives the snapshot retrieval time.

`get_bus_arrivals` accepts a full pole code such as `M127_1` or `M127/1`. It uses the ZIP routes that serve the pole and checks the live ordered stops for each direction. `stops_away` is a difference in station order. Vehicles reported at or departed from the target pole appear in separate lists. If the live and ZIP pole codes conflict, the affected pole can remain unmatched. The feed supplies no arrival time in minutes.

`get_bus_diversions` preserves the published period and full stop labels, including temporary stops that share an original stop's code. Notices can include future dates. The tested feed supplies no direction per notice. [Transport Bureau bus information](https://www.dsat.gov.mo/dsat/subpage.aspx?a_id=1610598965)

## Original proof-of-concept commands

```powershell
python search_datasets.py '車位'
python fetch_dataset.py ea50a770-cc35-47cc-a3ba-7f60092d4bc4
```

## Testing and acceptance

Run the local regression suite with `uv run --locked python -m unittest discover -s tests`. Open a separate Codex session to test the registered MCP server with either question set below.

- [Car park search test questions](https://github.com/WindoC/macau-data-mcp/blob/master/docs/parking-test-questions.md)
- [Bus route search test questions](https://github.com/WindoC/macau-data-mcp/blob/master/docs/bus-route-test-questions.md)
- [Previous acceptance test results](https://github.com/WindoC/macau-data-mcp/blob/master/docs/mcp-acceptance-2026-12-26.md)

## Other project documentation

- [Catalogue research and search tests](https://github.com/WindoC/macau-data-mcp/blob/master/docs/research.md)
- [Data resources and retrieval tests](https://github.com/WindoC/macau-data-mcp/blob/master/docs/resource-access.md)
- [Architecture](https://github.com/WindoC/macau-data-mcp/blob/master/docs/architecture.md) · [Roadmap](https://github.com/WindoC/macau-data-mcp/blob/master/docs/roadmap.md)
