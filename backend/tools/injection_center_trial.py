"""One-off offline reconciliation of the approved Huaxing sample only.

Run with an empty, isolated SQLite DATABASE_URL under the checkout's .local-dev.
No paths to private documents, uploaded originals or fixture data are bundled.
"""

from argparse import ArgumentParser
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from app.core.config import settings
from app.db import SessionLocal, engine, init_db
from app.models.injection_center import Draft, Master, Shot
from app.services.injection_center.engine import HOLD, blank
from app.services.injection_center.excel import masters, number, preview_warehouse, txt
from openpyxl import load_workbook
from openpyxl.utils import column_index_from_string
from openpyxl.utils.datetime import from_excel
from sqlalchemy import select

EXPECTED = "7e85b2198fa8e04a0a69abf63b3036573e2288a8dcf29814ef24f1a41da7ed33"


def iso(v):
    if not v:
        return ""
    if isinstance(v, (int, float)):
        v = from_excel(v)
    return v.date().isoformat() if isinstance(v, datetime) else str(v)


def prepare(path):
    if sha256(path.read_bytes()).hexdigest() != EXPECTED:
        raise ValueError("仅适用于经核对的 11 月 26 日快照")
    with ZipFile(path) as z:
        notes = {
            node.get("ref"): "".join(node.itertext()).strip().splitlines()[-1]
            for p in z.namelist()
            if p.startswith("xl/comments") and p.endswith(".xml")
            for node in ET.fromstring(z.read(p)).iter(
                "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}comment"
            )
            if "".join(node.itertext()).strip()
        }
    if any(notes.get(key) != "华登退单" for key in ("M135", "M307")):
        raise ValueError("退单批注缺失")
    data = blank()
    data.update(source="华兴 · 2026.11.26 离线试跑", anchor="2026-11-26T15:23")
    wb = load_workbook(path, data_only=True, read_only=True, keep_links=False)
    sheet = wb["Sheet1"]
    shots = []
    for n, row in enumerate(
        sheet.iter_rows(max_row=484, max_col=835, values_only=True), 1
    ):

        def val(c, row=row):
            return row[column_index_from_string(c) - 1]

        def text(c):
            return txt(val(c))

        if n == 2:
            days = [
                iso(x) if k >= 53 and k % 2 == 1 and x else ""
                for k, x in enumerate(row)
            ]
        if n <= 3 or n in (209, 210):
            continue
        machine = text("B")
        if text("A"):
            limits = " · ".join(
                filter(
                    None,
                    [
                        text("K"),
                        text("M"),
                        *(notes.get(c + str(n), "") for c in "HIJK"),
                    ],
                )
            )
            data["machines"][machine] = {
                "id": machine,
                "workshop": "旧车间" if machine.startswith("旧") else "新车间",
                "rating": text("H").split()[0],
                "spec": text("H"),
                "kind": text("I"),
                "arm": text("J"),
                "limits": limits,
                "core": False
                if any(x in limits for x in ["不可抽芯", "抽芯不行", "抽不了"])
                else None,
                "ban": "PVC"
                if any(x in limits for x in ["不可啤PVC", "不可装PVC"])
                else "",
                "only": "PMMA MF-001" if "只可以啤PMMA" in limits else "",
                "reason": limits,
                "allow": "",
                "forbid": "",
            }
            continue
        if not text("H"):
            continue
        if not isinstance(val("M"), (int, float)):
            data["issues"].append(
                {
                    "row": n,
                    "machine": machine,
                    "mold": text("H"),
                    "name": text("I"),
                    "bill": text("J"),
                    "reason": "缺需啤数",
                }
            )
            continue
        oid = "hx-1126-" + str(n)
        mold = text("H")
        flag = text("E")
        assigned = n <= 421 and machine in data["machines"]
        status = flag if flag in HOLD else "已排" if assigned else "待核"
        data["tools"].setdefault(mold, {"mold": mold})
        note = " · ".join(
            s
            for s in [
                flag if flag and flag != "#N/A" else "",
                text("AS"),
                text("AT"),
                notes.get("M" + str(n)),
                "原机号 " + machine if machine and not assigned else "",
                "单价待核" if text("X") == "#N/A" else "",
            ]
            if s
        )
        r = {
            "id": oid,
            "bill": text("J"),
            "sku": text("K"),
            "mold": mold,
            "tool": mold,
            "name": text("I"),
            "machine": machine if assigned else "",
            "status": status,
            "rank": n,
            "sets": number(val("L")),
            "qty": number(val("M"), True, True),
            "target": number(val("P"), True, True),
            "rating": text("F"),
            "arm": text("G") if text("G") != "0" else "",
            "fixture": text("AW"),
            "material": text("T"),
            "color": text("R"),
            "powder": text("S"),
            "weight": number(val("U")),
            "gross": number(val("V")),
            "water": number(val("Q")),
            "price": number(val("X")) if isinstance(val("X"), (float, int)) else None,
            "ordered": iso(val("AA")),
            "due": iso(val("AC")),
            "urgent": "▲" in flag,
            "note": note,
            "warehouse": text("AS"),
            "source": f"华兴 11/26 · 第 {n} 行",
            "owner": "huaxing",
        }
        data["orders"][oid] = r
        if not assigned:
            data["issues"].append(
                {
                    "id": oid,
                    "row": n,
                    "machine": machine,
                    "mold": mold,
                    "name": r["name"],
                    "bill": r["bill"],
                    "reason": "机台区外" if n > 421 else "机号空白",
                }
            )
        total = 0
        for idx, x in enumerate(row):
            if idx < 53 or not x:
                continue
            d = days[idx if idx % 2 else idx - 1]
            if not d or not isinstance(x, (int, float)):
                raise ValueError((n, idx))
            total += x
            shots.append(
                Shot(
                    id=uuid4().hex,
                    line=oid,
                    factory="huaxing",
                    day=d,
                    shift="白班" if idx % 2 else "夜班",
                    qty=int(x),
                    actor="原表",
                    stamp=data["anchor"],
                    note=r["source"],
                )
            )
        if (total, r["qty"] - total) != (val("N"), val("O")):
            raise ValueError(n)
    wb.close()
    check = (
        len(data["machines"]),
        len(data["orders"]),
        len(data["tools"]),
        len(shots),
        sum(r["qty"] for r in data["orders"].values()),
        sum(s.qty for s in shots),
    )
    if check != (76, 378, 228, 1096, 4650866, 1595305):
        raise ValueError(check)
    print(
        "机台 明细 模号 班次 需啤 已啤",
        check,
        "欠啤",
        check[-2] - check[-1],
        "批注",
        len(notes),
    )
    return data, shots


def run():
    parser = ArgumentParser()
    parser.add_argument("schedule", type=Path)
    parser.add_argument("catalog", type=Path)
    parser.add_argument("warehouse", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2] / ".local-dev"
    if (
        not settings.injection_center_enabled
        or settings.app_env not in ("development", "local", "test")
        or engine.dialect.name != "sqlite"
        or not Path(engine.url.database).resolve().is_relative_to(root.resolve())
    ):
        raise RuntimeError("仅可在本工作树的隔离 SQLite 库试跑")
    data, shots = prepare(args.schedule)
    wb = load_workbook(args.catalog, read_only=True, data_only=True, keep_links=False)
    master = masters(wb, "华兴 · 2026.11.03 机安 / 单价（试跑）")
    wb.close()
    init_db()
    with SessionLocal.begin() as db:
        if (
            db.scalar(select(Draft.factory).limit(1))
            or db.scalar(select(Shot.id).limit(1))
            or db.scalar(select(Master.factory).limit(1))
        ):
            raise RuntimeError("已有业务记录，拒绝覆盖")
        db.add_all(Master(factory="huaxing", mold=k, data=v) for k, v in master.items())
        db.add_all(shots)
        db.add(Draft(factory="huaxing", version=1, data=data))
        db.flush()
        sample = preview_warehouse(db, "huaxing", data, args.warehouse.read_bytes())[
            "rows"
        ]
        print(
            "本厂历史参考模号",
            len(master),
            "仓库明细",
            len(sample),
            "需啤",
            sum(x["qty"] for x in sample),
            "待补工模",
            len({x["mold"].upper() for x in sample if x.get("missingMaster")}),
            "库存待核",
            sum(bool(x.get("inventoryReview")) for x in sample),
            "有本厂参考",
            sum(x["mold"].upper() in master for x in sample),
        )


if __name__ == "__main__":
    run()
