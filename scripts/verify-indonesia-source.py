"""Verify the pinned Indonesia service and the explicitly enumerated Vue replacements, offline."""
from collections import Counter
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys

ROOT = Path(__file__).resolve().parents[1] / "services" / "indonesia-shipping"
HASH = re.compile(r"[a-f0-9]{64}")
CORE = {
    "web/src/deployment.ts", "web/src/auth/permissions.ts", "web/src/auth/nexusSessionSync.ts",
    "web/src/auth/validateExportSession.ts", "web/src/layouts/workspaceMenu.ts",
}
PAGES = "Customers Products ToolMaterials SupplierSummary Quotes Dictionaries Schedules Purchase MoldingPos MaterialAlerts Outbound Shipments".split()
ENTRY = {
    "web/index.html", "web/src/main.ts", "web/src/App.vue", "web/src/router/index.ts",
    "web/src/layouts/AppLayout.vue", "web/src/styles/theme.css", "web/src/api/client.ts",
    "web/src/components/ShipmentSheetTable.vue", "web/src/features/shipments/grid.ts",
    *(f"web/src/pages/{page}Page.vue" for page in PAGES),
}
PROTECTED_DIRS = ("src", "tests", "db", "docs", "seed", "web/public", "web/vendor")


def read(root, name):
    return json.loads((root / name).read_text(encoding="utf-8"))


def checked_path(root, name):
    path = PurePosixPath(name)
    if not path.parts or path.is_absolute() or any(x in name for x in ("\\", ":")) or ".." in path.parts or str(path) != name:
        raise ValueError(f"unsafe manifest path {name!r}")
    result = root / path
    if not result.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"manifest path escapes service {name!r}")
    return result


def is_util(name):
    return bool(re.fullmatch(r"web/src/utils/[^/]+\.ts", name)) and not name.endswith(".test.ts")


def protected(name):
    return not name.startswith("web/") or name.startswith(("web/public/", "web/vendor/")) or is_util(name) or name in CORE


def category(name):
    for prefix, group in (
        ("src/", ".NET source"), ("tests/", ".NET tests"), ("db/", "database"), ("seed/", "seed"),
        ("docs/", "service docs"), ("web/public/", "public templates/assets"), ("web/vendor/", "vendor"),
    ):
        if name.startswith(prefix):
            return group
    if is_util(name):
        return "production TS utils"
    if name in CORE:
        return "core infrastructure"
    if name in ("IndoShipping.sln", "Dockerfile"):
        return name
    return "other unchanged files"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(root):
    upstream, nexus = read(root, "UPSTREAM.json"), read(root, "NEXUS_PATCHES.json")
    if nexus["upstream_commit"] != upstream["commit"] or nexus["vue_frontend_boundary"]["manifest"] != "VUE_FRONTEND_BOUNDARY.json":
        raise ValueError("upstream commit or Vue manifest reference mismatch")
    boundary = read(root, "VUE_FRONTEND_BOUNDARY.json")
    if boundary["schema"] != 1 or not boundary["reason"] or not re.fullmatch(r"[a-f0-9]{40}", boundary["reference_commit"]):
        raise ValueError("invalid Vue boundary metadata")
    original, adapted = upstream["files"], nexus["adapted_files"]
    extra, replacements = boundary["additional_pinned_files"], boundary["replacements"]
    variants, required = boundary["checkout_eol_hashes"], set(boundary["required_vue_files"])
    expected = {**original, **adapted, **extra}
    errors, counts, checkout = [], Counter(), 0
    if set(adapted) - original.keys() or extra.keys() & original.keys() or extra.keys() & replacements.keys():
        errors.append("inconsistent upstream, adaptation or additional pin lists")
    if not ENTRY <= required or not CORE <= expected.keys() or not set(replacements.values()) <= required:
        errors.append("mandatory Vue routes, replacement targets or infrastructure entries missing")
    all_utils = {p.relative_to(root).as_posix() for p in (root / "web/src/utils").glob("*.ts") if is_util(p.relative_to(root).as_posix())}
    if len(all_utils) != 55 or all_utils != set(boundary["production_utils"]) or all_utils != {n for n in expected if is_util(n)}:
        errors.append("production util set differs from the 55 pinned paths")
    for folder in PROTECTED_DIRS:
        for file in (root / folder).rglob("*"):
            rel = file.relative_to(root)
            if folder in ("src", "tests") and any(part in ("bin", "obj", "TestResults") for part in rel.parts[1:-1]):
                continue
            if file.is_file() and rel.as_posix() not in expected:
                errors.append(f"unlisted protected file {rel.as_posix()}")
    for name, hashes in variants.items():
        if name not in expected or name in replacements or not hashes or not all(HASH.fullmatch(h) for h in hashes):
            errors.append(f"invalid checkout digest entry {name}")
    for name, value in expected.items():
        path = checked_path(root, name)
        if not HASH.fullmatch(value):
            errors.append(f"invalid pin {name}")
        if name in replacements:
            continue
        if not path.is_file():
            errors.append(f"missing pinned file {name}")
            continue
        observed = digest(path)
        if observed != value:
            # Only exact full-file Git LF/CRLF hashes enumerated for this path are accepted.
            # Never normalize, strip or otherwise transform bytes during verification.
            if observed not in variants.get(name, ()):
                errors.append(f"SHA-256 mismatch {name} ({observed})")
            else:
                checkout += 1
        counts[category(name)] += 1
    for old, target in replacements.items():
        path = checked_path(root, old)
        if protected(old) or not target.startswith("web/") or protected(target):
            errors.append(f"forbidden Vue replacement {old} -> {target}")
        if old != target and path.exists():
            errors.append(f"retired implementation still present {old}")
    for target in sorted(required):
        file = checked_path(root, target)
        if not target.startswith("web/") or not file.is_file() or not file.stat().st_size:
            errors.append(f"missing Vue replacement/entry {target}")
    if errors:
        raise ValueError("\n".join(errors))
    print(f"Upstream {upstream['commit']}: {len(original)} files, {len(adapted)} documented Nexus pins")
    print(f"Vue boundary {boundary['reference_commit']}: {len(replacements)} named replacements ({len(replacements.keys() - original.keys())} Nexus-only), {len(required)} required files including all 12 pages")
    print(f"Exact SHA-256: {sum(counts.values())} files, including {len(extra)} additional Nexus pins; {checkout} matched explicit checkout byte hashes")
    for name, total in sorted(counts.items()):
        print(f"  {name}: {total}")


if __name__ == "__main__":
    try:
        verify(ROOT)
    except (OSError, KeyError, ValueError) as error:
        sys.exit(f"Source integrity mismatch: {error}")
