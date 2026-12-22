"""Unconfirmed restrictions found in plant machine notes. Never infer from machine type."""

import re
from functools import lru_cache
from unicodedata import normalize

# Match actual resin names, including PC+ABS, without treating e.g. PC as part of PCBA.
_RESIN = (
    r"(?:PVC|PC|ABS|PP|PE|POM|PMMA|TPR|TPE|TPU|PS|HIPS|HDPE|LDPE|PA6[6]?|PET|PBT|AS)"
)
_NEGATIVE = (
    r"(?:不(?:能|可|准|宜|适合)|禁止|禁用|不可以|严禁)(?:使用|用|生产|啤|做|装)?"
)
_NOTE = re.compile(
    rf"{_NEGATIVE}(?P<after>{_RESIN})(?![A-Z])|"
    rf"(?<![A-Z])(?P<before>{_RESIN})(?:不行|禁用|不能啤|不能用|不可用|不允许)"
)


@lru_cache(maxsize=2048)
def _cautions(limits, reason, ban):
    found = {}
    for note in (limits, reason):
        for clause in re.split(r"[·。；;,\n，]", note):
            raw = re.sub(r"\s+", "", normalize("NFKC", clause).upper())
            for match in _NOTE.finditer(raw):
                resin = match["after"] or match["before"]
                if resin not in ban:
                    found.setdefault(resin, clause.strip()[:100])
    return tuple(found.items())


def material_text(value):
    return " ".join(normalize("NFKC", value or "").upper().split())


def cautions(machine, bans):
    return _cautions(
        machine.get("limits") or "", machine.get("reason") or "", tuple(bans)
    )


def matches_material(resin, material):
    return re.search(rf"(?<![A-Z]){resin}(?![A-Z])", material) is not None
