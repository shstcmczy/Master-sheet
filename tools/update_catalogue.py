import argparse
import base64
from collections import Counter
from pathlib import Path
import json
import re

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from coa_registry import assign_coas, save_registry


def text(value):
    return "" if value is None else str(value)


def body_value(cell):
    value = cell.value
    if isinstance(value, (int, float)):
        match = re.fullmatch(r"(#,##)?0(?:\.(0+))?(%)?", cell.number_format)
        if match:
            grouped, decimals, percent = match.groups()
            precision = len(decimals or "")
            if percent:
                return format(value, f".{precision}%")
            separator = "," if grouped else ""
            return format(value, f"{separator}.{precision}f")
    return text(value)


def heading_value(cell):
    return " ".join(text(cell.value).split())


def quotation(sheet):
    merges = {
        (merge.min_row, merge.min_col): (merge.size["rows"], merge.size["columns"])
        for merge in sheet.merged_cells.ranges
    }
    anchors = {
        (row, col): sheet.cell(merge.min_row, merge.min_col)
        for merge in sheet.merged_cells.ranges
        if merge.min_row >= 8
        for row in range(merge.min_row, merge.max_row + 1)
        for col in range(merge.min_col, merge.max_col + 1)
    }
    width = max(
        cell.column
        for row in sheet.iter_rows(min_row=6)
        for cell in row
        if cell.value is not None
    )
    def cells(row, stringify, include_empty):
        return [
            [cell.column, stringify(cell), *merges.get((row, cell.column), (1, 1))]
            for cell in sheet[row][:width]
            if not isinstance(cell, MergedCell) and (include_empty or cell.value is not None)
        ]

    head = [cells(row, heading_value, False) for row in (6, 7)]
    if sheet["C6"].value != "Supplier Name":
        raise ValueError(f"English supplier header missing on {sheet.title}")

    body = []
    for row in range(8, sheet.max_row + 1):
        if not any(cell.value is not None for cell in sheet[row]):
            continue
        row_cells = cells(row, body_value, True)
        body.append({
            "cells": row_cells,
            "suppliers": [text(anchors.get((row, col), sheet.cell(row, col)).value) for col in (2, 3)],
            "note": len(row_cells) == 1 and row_cells[0][3] == width,
        })
    count = sum(bool(text(sheet.cell(row, 3).value).strip()) for row in range(8, sheet.max_row + 1))
    return {
        "count": count,
        "head": head,
        "rows": body,
        "width": width,
        "sourceLine": text(sheet["A3"].value),
        "title": text(sheet["A5"].value),
    }


def script_pattern(id_):
    return re.compile(r'(<script id="' + id_ + r'"[^>]*>)(.*?)(</script>)', re.DOTALL)


def replace_script(page, id_, value):
    edited, count = script_pattern(id_).subn(
        lambda match: match[1] + value + match[3], page
    )
    if count != 1:
        raise ValueError(f"Expected a single {id_} entry")
    return edited


def home_categories(workbook, workbook_path):
    home = workbook["Home 首页"]
    formulas = None
    for number, (en, zh, *_) in enumerate(home.iter_rows(min_row=7, values_only=True), 7):
        if not isinstance(zh, str):
            continue
        if en not in workbook.sheetnames:
            if formulas is None:
                formulas = load_workbook(workbook_path, data_only=False, keep_links=False)["Home 首页"]
            formula = text(formulas.cell(number, 1).value)
            link = re.match(r"^=HYPERLINK\(\"#'((?:[^']|'')+)'!", formula, re.I)
            if link:
                en = link[1].replace("''", "'")
        if en in workbook.sheetnames:
            yield {"key": en, "en": en, "zh": zh}


def order_ashwagandha_quotes(material):
    order = (
        "PE-09-5222ed5d4260959d",  # Jiahe 2.5%
        "PE-09-32502129e8208c1a",  # Jiahe 5%
        "PE-09-62b02e7e1fa969a0",  # Huaze 5%
    )
    rows = material["rows"]
    selected = [
        (position, row, row["cells"][0])
        for position, row in enumerate(rows)
        if row.get("coaId") in order
    ]
    if any(cell[0] != 1 or cell[2:] != [1, 1] for _, _, cell in selected):
        return
    positions_and_numbers = [(pos, cell[1]) for pos, _, cell in selected]
    ordered = sorted(selected, key=lambda item: order.index(item[1]["coaId"]))
    for (position, number), (_, row, cell) in zip(positions_and_numbers, ordered):
        cell[1] = number
        rows[position] = row


def build(workbook_path, root, version=None, pins=(), retire=()):
    index_path = root / "index.html"
    page = index_path.read_text(encoding="utf-8")
    old = json.loads(script_pattern("workbook-data").search(page)[2])
    prior_names = {m["id"]: m for m in old["materials"]}
    raw = workbook_path.read_bytes()
    workbook = load_workbook(workbook_path, data_only=True, keep_links=False)
    categories = list(home_categories(workbook, workbook_path))

    materials = []
    for id_, name, category, _, cached_count, unit, sheet_name, source, original_tab in workbook[
        "Materials 原料总表"
    ].iter_rows(min_row=7, max_col=9, values_only=True):
        if not id_:
            continue
        sheet = workbook[sheet_name]
        if text(sheet["A2"].value).split()[0] != id_:
            raise ValueError(f"Quotation material ID mismatch for {id_}: {sheet_name}")
        quote = quotation(sheet)
        if cached_count is not None and cached_count != quote["count"]:
            raise ValueError(f"Cached quote count differs from actual count for {id_}")
        prior = prior_names.get(id_)
        if prior and prior["name"] == name:
            names = prior["names"]
        else:
            bilingual = re.fullmatch(r"(.+?)\s+([\u3400-\u9fff].*)", name)
            english, chinese = bilingual.groups() if bilingual else (name, "")
            names = {"en": english, "zh": chinese}
        materials.append({
            **quote, "id": id_, "name": name, "names": names, "category": category,
            "unit": text(unit), "source": text(source),
            "originalTab": text(original_tab), "sheet": sheet_name,
        })

    counts = Counter(m["category"] for m in materials)
    quotes = Counter()
    for material in materials:
        quotes[material["category"]] += material["count"]
    if set(counts) != {c["key"] for c in categories}:
        raise ValueError("Home and master categories differ")
    if len(materials) != len({m["id"] for m in materials}):
        raise ValueError("Duplicate material ID")
    if len(materials) != len({m["sheet"] for m in materials}):
        raise ValueError("Duplicate quotation sheet reference")
    for category in categories:
        key = category["key"]
        category["count"] = counts[key]
        category["quotes"] = quotes[key]
        ids = [row[0] for row in workbook[key].iter_rows(min_row=7, values_only=True) if row[0]]
        if len(ids) != len(set(ids)) or set(ids) != {m["id"] for m in materials if m["category"] == key}:
            raise ValueError(f"Category and master ID lists differ: {key}")

    if version is None:
        date = re.search(r"\d{4}-\d{2}-\d{2}$", workbook_path.stem)
        if not date:
            raise ValueError("Pass --version YYYY-MM-DD for a workbook without a dated filename.")
        version = date[0]
    db = {
        "categories": categories, "materials": materials, "quotes": quotes.total(),
        "version": version, "filename": workbook_path.name,
    }
    registry = assign_coas(db, root, old, pins, retire)
    for material in materials:
        if material["id"] == "PE-09":
            order_ashwagandha_quotes(material)
            break
    serialized = json.dumps(db, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    page = replace_script(page, "workbook-data", serialized)
    page = replace_script(page, "workbook-file", base64.b64encode(raw).decode("ascii"))
    save_registry(root, registry)
    index_path.write_text(page, encoding="utf-8")
    print(f"{len(categories)} categories, {len(materials)} materials, {quotes.total()} supplier quote rows")
    print(f"{sum(len(m['coaPaths']) for m in materials)} supplier COA upload links")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Refresh the Materials Master catalogue and preserve COA links.")
    parser.add_argument("workbook", type=Path)
    parser.add_argument("--version", help="Workbook date for the catalogue, in YYYY-MM-DD")
    parser.add_argument("--pin", action="append", default=[], metavar="COA_ID=MATERIAL_ID:ROW")
    parser.add_argument("--retire", action="append", default=[], metavar="COA_ID")
    args = parser.parse_args()
    build(args.workbook, Path(__file__).resolve().parents[1], args.version, args.pin, args.retire)
