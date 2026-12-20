"""Link opening corrections to their original allocation and enforce its remaining credit."""
import sqlalchemy as sa
import hashlib
import json
from alembic import op
from app.migration_support.injection_planning_schema_0205 import define_tables
from app.migration_support.injection_planning_schema_0206 import add_allocations

revision="20261125_0206"
down_revision="20261125_0205"
branch_labels=None
depends_on=None


def recover_allocations(db,tables):
    o,c,p,k=(tables[name] for name in ("openings","candidates","previews","corrections"))
    allocations=[]
    reversals=[]
    for opening in db.execute(sa.select(o)).mappings():
        factory=opening["factory_id"]
        saved=db.execute(sa.select(p.c.payload,p.c.state,p.c.fingerprint).where(p.c.factory_id==factory,p.c.id==opening["preview_id"])).mappings().one()
        preview=saved["payload"]
        mark=hashlib.sha256(json.dumps(preview,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()
        if saved["state"]!="committed" or mark!=saved["fingerprint"]:
            raise RuntimeError("原期初对应的预览未确认或指纹不符")
        entries=preview.get("entries",[])
        rows={e.get("row_id"):e.get("decision",{}) for e in entries}
        if None in rows or len(rows)!=len(entries):raise RuntimeError("冻结来源行身份重复或缺失")
        candidates=db.execute(sa.select(c).where(c.c.factory_id==factory,c.c.preview_id==opening["preview_id"],
                    c.c.demand_id==opening["demand_id"])).mappings().all()
        original=[]
        expected={rid for rid,d in rows.items() if any(a.get("demand_id")==opening["demand_id"] and
                  a.get("measure")==opening["measure"] for a in d.get("allocations",[]))}
        if expected!={c["source_row"] for c in candidates} or len(expected)!=len(candidates):
            raise RuntimeError("冻结原分摊与候选来源未一一对应")
        for candidate in candidates:
            facts=[a for a in rows.get(candidate["source_row"],{}).get("allocations",[])
                   if a.get("demand_id")==opening["demand_id"] and a.get("measure")==opening["measure"]]
            if len(facts)!=1 or type(facts[0].get("shots")) is not int or facts[0]["shots"]<0:
                raise RuntimeError("原分摊缺少唯一冻结依据，请核实备份")
            amount=facts[0]["shots"]
            original.append(dict(factory_id=factory,id=candidate["id"],candidate_id=candidate["id"],
                                 opening_id=opening["id"],initial=amount,net=amount))
        if not original or sum(a["initial"] for a in original)!=opening["initial"]:
            raise RuntimeError("冻结分摊无法与原期初对平，请核实备份")
        corrections=db.execute(sa.select(k).where(k.c.factory_id==factory,k.c.opening_id==opening["id"])
                               .order_by(k.c.after_version)).mappings().all()
        if corrections and len(original)!=1:
            raise RuntimeError("多笔原分摊的历史冲正未标注归属，请先人工核对")
        if opening["version"]!=1+len(corrections):raise RuntimeError("期初修订与冲正笔数不符")
        for version,correction in enumerate(corrections,start=2):
            if correction["delta"]>=0 or correction["after_version"]!=version:
                raise RuntimeError("原冲正符号或修订顺序异常")
            original[0]["net"]+=correction["delta"]
            if original[0]["net"]<0:raise RuntimeError("原分摊冲正余额异常")
            reversals.append(dict(factory_id=factory,id=correction["id"],allocation_id=original[0]["id"]))
        if sum(a["net"] for a in original)!=opening["net"]:
            raise RuntimeError("原分摊净额与账面不一致")
        allocations.extend(original)
    return allocations,reversals


def upgrade():
    db=op.get_bind()
    md=sa.MetaData()
    initial=define_tables(md)
    new=add_allocations(md)
    allocations,reversals=recover_allocations(db,initial)
    md.create_all(db,tables=list(new.values()),checkfirst=False)
    if allocations:db.execute(new["allocations"].insert(),allocations)
    if reversals:db.execute(new["correction_allocations"].insert(),reversals)


def downgrade():
    db=op.get_bind()
    md=sa.MetaData()
    define_tables(md)
    new=add_allocations(md)
    if db.execute(sa.select(new["allocations"].c.id).limit(1)).first():
        raise RuntimeError("已有分摊，须从完整备份恢复")
    md.drop_all(db,tables=list(new.values()),checkfirst=False)
