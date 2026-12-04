"""Immutable allocation and reversal schema added after the initial P1 ledger."""
import sqlalchemy as sa


def add_allocations(md):
    p="injection_planning_"
    def relation(local,target):
        return sa.ForeignKeyConstraint(["factory_id",local],[p+target+".factory_id",p+target+".id"])
    def key(name):
        return sa.Column(name,sa.String(96),nullable=False)
    alloc=sa.Table(p+"allocations",md,key("factory_id"),key("id"),key("opening_id"),key("candidate_id"),
                   sa.Column("initial",sa.Integer,nullable=False),sa.Column("net",sa.Integer,nullable=False),
                   sa.PrimaryKeyConstraint("factory_id","id"),sa.UniqueConstraint("factory_id","candidate_id"),
                   relation("opening_id","openings"),relation("candidate_id","candidates"),
                   sa.CheckConstraint("initial >= 0 AND net >= 0 AND net <= initial"))
    corrections=sa.Table(p+"correction_allocations",md,key("factory_id"),key("id"),key("allocation_id"),
                         sa.PrimaryKeyConstraint("factory_id","id"),relation("id","corrections"),relation("allocation_id","allocations"))
    return {"allocations":alloc,"correction_allocations":corrections}
