from collections import defaultdict
from hashlib import sha256
import json
import re
from secrets import token_hex
import unicodedata


MATCH_FIELDS = ("offer", "terms", "spec")
MATERIAL_ID = re.compile(r"[A-Z]{2}-\d{2,}")
QUOTE_ID = re.compile(r"[A-Z]{2}-\d{2,}-[0-9a-f]{16}")
FILES = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".bmp", ".tif", ".tiff"}
SPEC_FIELDS = {"standard", "quality standard", "specification", "content", "protein content",
               "color value", "production process", "grade", "purity", "assay"}
TERM_FIELDS = {"moq", "packing", "packaging", "incoterms"}
OFFER_FIELDS = {"remarks"}


def normalize(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def supplier_alias(value):
    return "".join(char for char in normalize(value) if char.isalnum())


def keys(material_id, suppliers, *fields):
    return sorted(
        sha256(json.dumps([material_id, supplier, *fields], ensure_ascii=False).encode()).hexdigest()
        for supplier in suppliers
    )


def quote_rows(catalogue):
    for material in catalogue["materials"]:
        material_id = material["id"]
        if not MATERIAL_ID.fullmatch(material_id):
            raise ValueError(f"Invalid material ID: {material_id}")
        headings = {col: normalize(name) for col, name, _, _ in material["head"][0]}
        merged = {}
        for number, row in enumerate(material["rows"], 1):
            row.pop("coaId", None)
            if row["note"]:
                continue
            values = {col: value for col, (end, value) in merged.items() if end >= number}
            for col, value, rowspan, _ in row["cells"]:
                values[col] = value
                if rowspan > 1:
                    merged[col] = (number + rowspan - 1, value)
            suppliers = {supplier_alias(value) for value in row["suppliers"]} - {""}
            if not suppliers:
                raise ValueError(f"No supplier for quotation {material_id}:{number}")
            spec, terms, extra = (
                sorted(normalize(values.get(col, "")) for col, label in headings.items()
                       if label in names and values.get(col, "").strip())
                for names in (SPEC_FIELDS, TERM_FIELDS, OFFER_FIELDS)
            )
            fingerprints = {
                "offer": keys(material_id, suppliers, spec, terms, extra),
                "terms": keys(material_id, suppliers, spec, terms),
                "spec": keys(material_id, suppliers, spec),
            }
            yield f"{material_id}:{number}", row, fingerprints


def attachments(root, quote_id):
    directory = root / "coa" / quote_id
    return directory.is_dir() and any(
        f.is_file() and f.suffix.lower() in FILES for f in directory.iterdir()
    )


def assign_coas(catalogue, root, pins=(), retire=()):
    registry_file = root / "coa" / "quotes.json"
    registry = json.loads(registry_file.read_text(encoding="utf-8")) if registry_file.exists() else {}
    if any(not QUOTE_ID.fullmatch(quote_id) for quote_id in registry):
        raise ValueError("Invalid quotation identifier in the COA registry")
    offers = {loc: (row, signatures) for loc, row, signatures in quote_rows(catalogue)}
    for quote_id in retire:
        if quote_id not in registry:
            raise ValueError(f"No such COA ID to retire: {quote_id}")
        registry[quote_id]["retired"] = True

    matched = {}
    for pin in pins:
        quote_id, equals, loc = pin.partition("=")
        if (
            not equals
            or quote_id not in registry
            or registry[quote_id].get("retired")
            or loc not in offers
            or not quote_id.startswith(loc.split(":")[0] + "-")
            or loc in matched
            or quote_id in matched.values()
        ):
            raise ValueError(f"Invalid or duplicate COA pin: {pin}")
        matched[loc] = quote_id

    for field in MATCH_FIELDS:
        old_ids = defaultdict(set)
        for quote_id, record in registry.items():
            if not record.get("retired"):
                for signature in record[field]:
                    old_ids[signature].add(quote_id)
        candidates = defaultdict(list)
        for loc, (_, signatures) in offers.items():
            if loc not in matched:
                possible = set().union(*(old_ids[key] for key in signatures[field]))
                if len(possible) == 1:
                    candidates[possible.pop()].append(loc)
        used = set(matched.values())
        for quote_id, locations in candidates.items():
            if quote_id not in used and len(locations) == 1:
                matched[locations[0]] = quote_id

    unmatched = {loc.split(":")[0] for loc in offers.keys() - matched.keys()}
    used = set(matched.values())
    unresolved = sorted(
        quote_id for quote_id, record in registry.items()
        if not record.get("retired") and quote_id not in used
        and quote_id.rsplit("-", 1)[0] in unmatched and attachments(root, quote_id)
    )
    if unresolved:
        raise ValueError(
            "Existing COAs need an explicit association before updating: " + ", ".join(unresolved)
            + ". Pin the ID to the correct row or retire it if that quotation was removed."
        )

    for loc, (row, signatures) in offers.items():
        quote_id = matched.get(loc)
        if not quote_id:
            material_id = loc.split(":")[0]
            quote_id = f"{material_id}-{token_hex(8)}"
            while quote_id in registry:
                quote_id = f"{material_id}-{token_hex(8)}"
            registry[quote_id] = {field: [] for field in MATCH_FIELDS}
        row["coaId"] = quote_id
        for field in MATCH_FIELDS:
            registry[quote_id][field] = sorted(set(registry[quote_id][field]) | set(signatures[field]))
    return registry


def save_registry(root, registry):
    coa = root / "coa"
    coa.mkdir(exist_ok=True)
    for quote_id in registry:
        target = coa / quote_id
        target.mkdir(exist_ok=True)
        (target / ".gitkeep").touch(exist_ok=True)
    (coa / "quotes.json").write_text(
        json.dumps(registry, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
