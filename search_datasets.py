"""Search the Macau government open data catalogue for dataset UUIDs."""

import argparse
import json

from fetch_dataset import portal_data


def search_datasets(keyword, *, kind=None, category_id="", department_id="",
                    data_format="", page=1, rows=10):
    """Return a page of catalogue results ready to pass to the fetch PoC."""
    if page < 1 or rows < 1:
        raise ValueError("page and rows must be positive")
    if kind not in (None, "api", "file", "url"):
        raise ValueError("kind must be api, file or url")

    result = portal_data("/datadir/search", method="POST", body={
        "key": keyword.strip(),
        "page": page,
        "rows": rows,
        "sortBy": "hot",
        "orderBy": "",
        "categoryId": str(category_id),
        "deptId": str(department_id),
        "dataFormat": data_format,
        "fileType": "",
        "api": kind == "api",
        "file": kind == "file",
        "url": kind == "url",
    })
    items = []
    for item in result.get("items") or []:
        dataset_uuid = item["id"]
        items.append({
            "dataset_uuid": dataset_uuid,
            "title": item["name"].split("☯", 1)[0].strip(),
            "description": (item.get("description") or "").split("☯", 1)[0].strip(),
            "department": (item.get("deptName") or "").split(",", 1)[0].strip(),
            "department_id": item.get("deptId"),
            "categories": [label.split(",", 1)[0].strip() for label in item.get("theme") or []],
            "formats": [part.strip() for part in (item.get("dataFormat") or "").split(",") if part.strip()],
            "kinds": [name for name, flag in (("api", "isApi"), ("file", "isFile"), ("url", "isUrl"))
                      if item.get(flag) in (1, "1")],
            "open_type": item.get("openType"),
            "updated_at": item.get("updateTime"),
            "source": f"https://data.gov.mo/Detail?id={dataset_uuid}",
        })
    return {
        "page": result["page"],
        "rows": result["rows"],
        "total": result["total"],
        "page_total": result["pageTotal"],
        "items": items,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("keyword", help="Catalogue keyword or phrase")
    parser.add_argument("--kind", choices=("api", "file", "url"))
    parser.add_argument("--category-id", default="")
    parser.add_argument("--department-id", default="")
    parser.add_argument("--format", dest="data_format", default="")
    parser.add_argument("--page", type=int, default=1)
    parser.add_argument("--rows", type=int, default=10)
    try:
        result = search_datasets(**vars(parser.parse_args()))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
