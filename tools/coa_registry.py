from collections import defaultdict
from hashlib import sha256
import json
import re
from secrets import token_hex
import unicodedata


MATERIAL_ID = re.compile(r"[A-Z]{2}-\d{2,}")
QUOTE_ID = re.compile(r"[A-Z]{2}-\d{2,}-[0-9a-f]{16}")
FILES = {".pdf", ".doc", ".docx", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".bmp", ".tif", ".tiff"}


def supplier_alias(value):
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return "".join(char for char in normalized if char.isalnum())


def supplier_groups(material):
    material_id = material["id"]
    if not MATERIAL_ID.fullmatch(material_id):
        raise ValueError(f"Invalid material ID: {material_id}")
    groups = []
    for number, row in enumerate(material["rows"], 1):
        if row["note"]:
            continue
        names = {supplier_alias(value) for value in row["suppliers"]} - {""}
        if not names:
            raise ValueError(f"No supplier for quotation {material_id}:{number}")
        aliases = {sha256(f"{material_id}:{name}".encode()).hexdigest() for name in names}
        members = [(number, row)]
        for group in groups[:]:
            if group["aliases"] & aliases:
                aliases.update(group["aliases"])
                members.extend(group["members"])
                groups.remove(group)
        groups.append({"aliases": aliases, "members": members})
    for group in groups:
        group["members"].sort(key=lambda member: member[0])
    return sorted(groups, key=lambda group: group["members"][0][0])


def read_registry(root, previous_catalogue):
    path = root / "coa" / "quotes.json"
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if previous.get("version") == 2:
        return previous["suppliers"]

    # The original catalogue kept a separate upload directory for each offer.
    registry = {}
    migrated = set()
    for material in previous_catalogue["materials"]:
        for group in supplier_groups(material):
            dirs = list(dict.fromkeys(row["coaId"] for _, row in group["members"] if "coaId" in row))
            if dirs:
                registry[dirs[0]] = {"aliases": sorted(group["aliases"]), "directories": dirs}
                migrated.update(dirs)
    unmapped = set(previous) - migrated
    if any(has_attachments(root, [folder]) for folder in unmapped):
        raise ValueError("Some existing COA directories could not be matched to a supplier.")
    return registry


def has_attachments(root, folders):
    return any(
        path.is_file() and path.suffix.lower() in FILES
        for folder in folders
        for path in (root / "coa" / folder).glob("*")
    )


def set_coa_paths(material, supplier_id, record, members):
    single_rule = record.get("directoryByColumn")
    rules = record.get("directoryRules", [single_rule] if single_rule else [])
    if not rules:
        material["coaPaths"][supplier_id] = record["directories"]
        for _, row in members:
            row["coaId"] = supplier_id
        return

    columns = {heading.casefold(): col for col, heading, *_ in material["head"][0]}
    by_column = {}
    for rule in rules:
        column_name = rule["column"]
        column = columns.get(column_name.casefold())
        if column is None:
            raise ValueError(f"Missing COA matching column {column_name!r} for {supplier_id}")
        by_column.setdefault(column, {}).update(rule["values"])
    alternate_directories = {directory for values in by_column.values() for directory in values.values()}
    shared = [folder for folder in record["directories"] if folder not in alternate_directories]
    if supplier_id not in shared or not alternate_directories.issubset(record["directories"]):
        raise ValueError(f"Invalid separate COA directory for {supplier_id}")

    for _, row in members:
        matches = set()
        for col, value, *_ in row["cells"]:
            if col in by_column:
                directory = by_column[col].get(" ".join(value.casefold().split()))
                if directory:
                    matches.add(directory)
        if len(matches) > 1:
            raise ValueError(f"Conflicting COA directories for an offer from {supplier_id}")
        directory = next(iter(matches), None)
        row["coaId"] = directory or supplier_id
        material["coaPaths"][row["coaId"]] = [directory] if directory else shared
        if directory:
            material["separateCoas"] = True


def assign_coas(catalogue, root, previous_catalogue, pins=(), retire=()):
    registry = read_registry(root, previous_catalogue)
    directory_owners = {}
    for supplier_id, record in registry.items():
        for folder in record["directories"]:
            if not QUOTE_ID.fullmatch(folder) or folder in directory_owners:
                raise ValueError(f"Invalid or duplicated COA directory: {folder}")
            directory_owners[folder] = supplier_id
        if directory_owners.get(supplier_id) != supplier_id:
            raise ValueError(f"Invalid supplier COA identifier: {supplier_id}")

    for folder in retire:
        if folder not in directory_owners:
            raise ValueError(f"No such supplier COA ID to retire: {folder}")
        registry[directory_owners[folder]]["retired"] = True

    pinned = {}
    for pin in pins:
        folder, equals, location = pin.partition("=")
        supplier_id = directory_owners.get(folder)
        if not equals or not supplier_id or registry[supplier_id].get("retired") or location in pinned:
            raise ValueError(f"Invalid or duplicate supplier COA pin: {pin}")
        pinned[location] = supplier_id

    by_alias = defaultdict(set)
    for supplier_id, record in registry.items():
        if not record.get("retired"):
            for alias in record["aliases"]:
                by_alias[alias].add(supplier_id)

    active = set()
    materials_with_new_suppliers = set()
    for material in catalogue["materials"]:
        material_id = material["id"]
        material["coaPaths"] = {}
        for group in supplier_groups(material):
            overrides = set()
            for number, _ in group["members"]:
                location = f"{material_id}:{number}"
                if location in pinned:
                    overrides.add(pinned.pop(location))
            matches = overrides or set().union(*(by_alias[alias] for alias in group["aliases"]))
            if len(matches) > 1:
                raise ValueError(f"Multiple COA records match one supplier on {material_id}. Pin the correct ID.")
            if matches:
                supplier_id = matches.pop()
                if supplier_id.rsplit("-", 1)[0] != material_id:
                    raise ValueError(f"Supplier COA {supplier_id} belongs to another material.")
            else:
                materials_with_new_suppliers.add(material_id)
                supplier_id = f"{material_id}-{token_hex(8)}"
                while supplier_id in directory_owners:
                    supplier_id = f"{material_id}-{token_hex(8)}"
                registry[supplier_id] = {"aliases": [], "directories": [supplier_id]}
                directory_owners[supplier_id] = supplier_id
            record = registry[supplier_id]
            record["aliases"] = sorted(set(record["aliases"]) | group["aliases"])
            set_coa_paths(material, supplier_id, record, group["members"])
            active.add(supplier_id)

    if pinned:
        raise ValueError("No such quotation row for supplier COA pin: " + ", ".join(pinned))
    unresolved = sorted(
        supplier_id for supplier_id, record in registry.items()
        if supplier_id not in active and not record.get("retired")
        and supplier_id.rsplit("-", 1)[0] in materials_with_new_suppliers
        and has_attachments(root, record["directories"])
    )
    if unresolved:
        raise ValueError(
            "Existing supplier COAs need an explicit association before updating: "
            + ", ".join(unresolved)
            + ". Pin the ID to the correct row or retire it if that supplier was removed."
        )
    return registry


def save_registry(root, registry):
    coa = root / "coa"
    coa.mkdir(exist_ok=True)
    for supplier_id in registry:
        target = coa / supplier_id
        target.mkdir(exist_ok=True)
        (target / ".gitkeep").touch(exist_ok=True)
    (coa / "quotes.json").write_text(
        json.dumps({"version": 2, "suppliers": registry}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
