"""Turn public resource responses into bounded records for the MCP tools."""

import csv
import io
import json
from collections import Counter
from datetime import date, time, timedelta
from itertools import islice
from pathlib import PurePosixPath
from xml.etree import ElementTree
from zipfile import ZipFile

import xlrd


TABLE_SUFFIXES = {"xls", "xlsx", "csv", "dbf"}
MAX_EXPANDED_BYTES = 128 * 1024 * 1024
MAX_MEMBER_BYTES = 32 * 1024 * 1024
XLS_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def read_json(data):
    document = json.loads(data)
    for _ in range(6):
        if isinstance(document, str) and document.lstrip().startswith(("{", "[", '"')):
            document = json.loads(document)
            continue
        if not isinstance(document, dict):
            break
        code = document.get("errCode", document.get("code") if "data" in document else None)
        if document.get("success") is False or code not in (None, 0, "0"):
            raise ValueError("Data provider reported an unsuccessful result")
        if "success" in document or not ("data" in document and code is not None):
            break
        document = document["data"]

    if isinstance(document, dict) and isinstance(document.get("value"), dict):
        value = document["value"]
        if isinstance(value.get("values"), list):
            keys = ("title", "unit", "minYear", "maxYear", "periodType", "indicatorRemarks")
            series = {key: value[key] for key in keys if key in value}
            return value["values"], {"series": series}
    return document if isinstance(document, list) else [document], {}


def xml_value(node):
    if not node.attrib and not len(node):
        return (node.text or "").strip()
    fields = dict(node.attrib)
    children = Counter(child.tag for child in node)
    for child in node:
        value = xml_value(child)
        key = child.tag if child.tag not in node.attrib else f"element:{child.tag}"
        if children[child.tag] > 1:
            fields.setdefault(key, []).append(value)
        else:
            fields[key] = value
    if node.text and node.text.strip():
        fields["#text"] = node.text.strip()
    return fields


def json_cell(value):
    return str(value) if isinstance(value, (date, time, timedelta)) else value


def table_rows(rows):
    labels = next((row for row in rows if any(
        value is not None and (not isinstance(value, str) or value.strip()) for value in row
    )), ())
    if not labels:
        return
    names = []
    used = set()
    for index, label in enumerate(labels, 1):
        name = str(label).strip() if label is not None else ""
        name = name or f"column_{index}"
        while name in used:
            name += "_"
        names.append(name)
        used.add(name)
    for values in rows:
        if any(value is not None and value != "" for value in values):
            yield dict(zip(names, map(json_cell, values)))


def select_records(records, where, offset, limit):
    if where:
        records = (row for row in records if isinstance(row, dict)
                   and all(key in row and str(row[key]) == str(value) for key, value in where.items()))
    if limit is None:
        selected = list(islice(records, offset, None))
        return {"records": selected, "offset": offset, "returned": len(selected), "next_offset": None}
    window = list(islice(records, offset, offset + limit + 1))
    selected = []
    bytes_left = 96 * 1024
    for row in window[:limit]:
        row_size = len(json.dumps(row, ensure_ascii=False, allow_nan=False).encode("utf-8"))
        if row_size > bytes_left:
            if not selected:
                raise ValueError("A single record exceeds the 96 KiB output limit")
            break
        selected.append(row)
        bytes_left -= row_size
    return {"records": selected, "offset": offset, "returned": len(selected),
            "next_offset": offset + len(selected) if len(window) > len(selected) else None}


def read_workbook(data, format_name, sheet, where, offset, limit):
    if format_name == "xlsx":
        from openpyxl import load_workbook

        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
        try:
            name = sheet or workbook.sheetnames[0]
            if name not in workbook.sheetnames:
                raise ValueError("Requested worksheet is unavailable")
            rows = table_rows(workbook[name].values)
            return {"format": format_name, "sheet": name, "sheets": workbook.sheetnames,
                    **select_records(rows, where, offset, limit)}
        finally:
            workbook.close()

    try:
        workbook = xlrd.open_workbook(file_contents=data, on_demand=True)
        try:
            sheets = workbook.sheet_names()
            name = sheet or sheets[0]
            if name not in sheets:
                raise ValueError("Requested worksheet is unavailable")
            worksheet = workbook.sheet_by_name(name)
            rows = (tuple(xls_cell_value(cell, workbook.datemode) for cell in cells)
                    for cells in worksheet.get_rows())
            return {"format": format_name, "sheet": name, "sheets": sheets,
                    **select_records(table_rows(rows), where, offset, limit)}
        finally:
            workbook.release_resources()
    except xlrd.XLRDError as error:
        raise ValueError("Resource could not be read as an XLS workbook") from error


def xls_cell_value(cell, datemode):
    if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK, xlrd.XL_CELL_ERROR):
        return None
    if cell.ctype == xlrd.XL_CELL_DATE:
        return xlrd.xldate_as_datetime(cell.value, datemode)
    if cell.ctype == xlrd.XL_CELL_BOOLEAN:
        return bool(cell.value)
    if cell.ctype == xlrd.XL_CELL_NUMBER and cell.value.is_integer():
        return int(cell.value)
    return cell.value


def archive_path(name):
    return PurePosixPath(name.replace("\\", "/"))


def archive_table(data, archive_member, sheet, where, offset, limit):
    with ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        if sum(entry.file_size for entry in entries) > MAX_EXPANDED_BYTES:
            raise ValueError("Expanded archive exceeds the 128 MiB limit")
        if "xl/workbook.xml" in archive.namelist():
            if archive_member is not None:
                raise ValueError("Use sheet to select an XLSX worksheet")
            return read_workbook(data, "xlsx", sheet, where, offset, limit)

        members = [(entry, archive_path(entry.filename).suffix[1:].lower())
                   for entry in entries if not entry.is_dir()]
        tables = [(entry, suffix) for entry, suffix in members if suffix in TABLE_SUFFIXES]
        if archive_member is None:
            if not tables:
                raise ValueError("ZIP archive has no supported XLS, XLSX, CSV or DBF tables")
            page = select_records(({"name": entry.filename, "format": suffix, "bytes": entry.file_size}
                                   for entry, suffix in tables), where, offset, limit)
            return {"format": "zip", "members": page.pop("records"), **page}

        target = str(archive_path(archive_member)).casefold()
        matches = [(entry, suffix) for entry, suffix in tables if str(archive_path(entry.filename)).casefold() == target]
        if not matches:
            matches = [(entry, suffix) for entry, suffix in tables
                       if archive_path(entry.filename).name.casefold() == target]
        if len(matches) != 1:
            raise ValueError("Select an available archive_member by its full path or unique filename")
        entry, suffix = matches[0]
        if entry.file_size > MAX_MEMBER_BYTES:
            raise ValueError("Archive member exceeds the 32 MiB limit")
        member = archive.read(entry)
        if suffix == "dbf":
            result = read_dbf(member, archive, entry.filename, where, offset, limit)
        else:
            content_type = "text/csv" if suffix == "csv" else "application/octet-stream"
            result = read_records(member, content_type, offset=offset, limit=limit, where=where,
                                  sheet=sheet, suffix=suffix, allow_archive=False)
        return {"archive_member": entry.filename, **result}


def read_dbf(data, archive, member_name, where, offset, limit):
    import shapefile

    codepage = str(archive_path(member_name).with_suffix(".cpg")).casefold()
    matches = [entry for entry in archive.infolist() if str(archive_path(entry.filename)).casefold() == codepage]
    if len(matches) > 1:
        raise ValueError("Ambiguous DBF code page file")
    entry = matches[0] if matches else None
    encoding = "utf-8"
    if entry is not None:
        if entry.file_size > 256:
            raise ValueError("Invalid DBF code page file")
        encoding = archive.read(entry).decode("utf-8-sig").strip() or encoding
        if encoding.isdecimal():
            encoding = f"cp{encoding}"
    try:
        with shapefile.Reader(dbf=io.BytesIO(data), encoding=encoding) as reader:
            records = ({name: json_cell(value) for name, value in record.as_dict().items()}
                       for record in reader.iterRecords())
            return {"format": "dbf", "encoding": encoding, **select_records(records, where, offset, limit)}
    except (shapefile.ShapefileException, LookupError) as error:
        raise ValueError("Archive member could not be read as a DBF table") from error


def read_xml(data):
    root = ElementTree.fromstring(data)
    metadata = {"root": root.tag, "root_attributes": root.attrib}
    tag_counts = Counter(child.tag for child in root)
    if len(tag_counts) == 1 and (len(root) > 1 or root[0].attrib):
        return (xml_value(child) for child in root), metadata
    return [xml_value(root)], metadata


def read_records(data, content_type, *, offset, limit, where, sheet=None, suffix="",
                 archive_member=None, allow_archive=True):
    if data.startswith(b"PK\x03\x04"):
        if not allow_archive and suffix != "xlsx":
            raise ValueError("Nested ZIP resources are not supported")
        if not allow_archive:
            with ZipFile(io.BytesIO(data)) as archive:
                if "xl/workbook.xml" not in archive.namelist():
                    raise ValueError("Archive member is not an XLSX workbook")
        return archive_table(data, archive_member, sheet, where, offset, limit)
    if archive_member is not None:
        raise ValueError("archive_member requires a ZIP container")
    if data.startswith(XLS_SIGNATURE):
        return read_workbook(data, "xls", sheet, where, offset, limit)

    metadata = {}
    prefix = data.removeprefix(b"\xef\xbb\xbf").lstrip()[:1]
    if content_type == "text/html":
        raise ValueError("Resource returned an HTML page")
    if "json" in content_type or prefix in (b"{", b"["):
        format_name = "json"
        records, metadata = read_json(data)
    elif "xml" in content_type or prefix == b"<":
        format_name = "xml"
        records, metadata = read_xml(data)
    elif content_type in ("text/csv", "application/csv") or suffix.lower() == "csv":
        format_name = "csv"
        records = table_rows(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))
    else:
        raise ValueError(f"Unsupported resource format ({content_type})")
    return {"format": format_name, **metadata, **select_records(records, where, offset, limit)}
