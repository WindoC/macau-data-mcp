# Macau Data MCP

[繁體中文](https://github.com/WindoC/macau-data-mcp/blob/master/README_CN.md)

Macau Data MCP is a read-only Model Context Protocol (MCP) server for Macau government open data. It runs locally over STDIO and works with Codex, Claude Code, and other MCP clients.

## What you can look up

- Search the official open data catalogue and inspect dataset definitions, fields, and available resources.
- Read pages from JSON, XML, Excel, and UTF-8 CSV resources, including supported tables in ZIP archives.
- Find nearby public car parks and check published availability and update times.
- Find direct or connecting bus journeys and list the stops on a route using official route data.

## Install from PyPI

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run the command below to launch the server over STDIO. `uvx` can obtain Python 3.12 and install the package dependencies. Queries need internet access to the government data sources. No user-supplied API key is required.

```sh
uvx --python 3.12 macau-data-mcp@0.1.1
```

### Codex

```sh
codex mcp add macau-data -- uvx --python 3.12 macau-data-mcp@0.1.1
```

### Claude Code

```sh
claude mcp add --transport stdio --scope user macau-data -- uvx --python 3.12 macau-data-mcp@0.1.1
```

Ask your client to search for `停車場` (public car parks) and return the first dataset with its source. The `how_to` tool lists available tools and provides usage examples.

## Run from source

From the repository root, install the locked dependencies and start the server over STDIO.

```sh
uv sync --locked
uv run --locked macau-data-mcp --transport stdio
```

Run the regression suite with `uv run --locked python -m unittest discover -s tests`. The Traditional Chinese guide includes GitHub Release installation, local Streamable HTTP setup, tool examples, and data limitations. [Traditional Chinese guide](https://github.com/WindoC/macau-data-mcp/blob/master/README_CN.md)

Dataset definitions and terms of use are available from the official source. [Macau government open data portal](https://data.gov.mo/)
