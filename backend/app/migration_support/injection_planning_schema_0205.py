"""Immutable SQL schema shared with revision 0205. Later revisions extend it separately."""
import sqlalchemy as sa


def define_tables(metadata):
    prefix = "injection_planning_"
    string = lambda name, size=96, **kw: sa.Column(name, sa.String(size), nullable=False, **kw)
    number = lambda name, **kw: sa.Column(name, sa.Integer, nullable=False, **kw)
    data = lambda name: sa.Column(name, sa.JSON, nullable=False)

    def relation(local, target, remote="id"):
        return sa.ForeignKeyConstraint(["factory_id", local], [prefix + target + ".factory_id", prefix + target + "." + remote])

    def table(name, *columns):
        return sa.Table(prefix + name, metadata, string("factory_id", 32), string("id"), *columns,
                        sa.PrimaryKeyConstraint("factory_id", "id"),
                        sa.ForeignKeyConstraint(["factory_id"], [prefix + "factories.id"]))

    factories = sa.Table(prefix + "factories", metadata, string("id", 32, primary_key=True), number("revision"),
                         sa.CheckConstraint("id IN ('huaxing','huakang-a','huakang-b','huadeng') AND revision >= 0"))
    masters = table("masters", string("kind", 32), string("code", 180), string("identity_key", 200),
                    number("version"), string("status", 24), sa.UniqueConstraint("factory_id", "kind", "identity_key"))
    versions = table("versions", string("master_id"), number("version"), string("status", 24), data("fields"),
                     data("prices"), string("actor"), string("recorded_at", 40), string("effective_from", 40),
                     sa.Column("effective_until", sa.String(40)), string("reason", 600), relation("master_id", "masters"),
                     sa.UniqueConstraint("factory_id", "master_id", "version"))
    physical = table("physical_molds", string("asset_id", 160, unique=True), relation("id", "masters"))
    links = table("version_links", string("version_id"), string("target_version_id"), string("role", 32),
                  relation("version_id", "versions"), relation("target_version_id", "versions"))
    profiles = table("profiles", string("signature", 64), number("version"), data("mapping"), string("state", 16),
                     string("actor"), string("recorded_at", 40), sa.UniqueConstraint("factory_id", "signature", "version"))
    sources = table("sources", string("digest", 64), number("size"), sa.UniqueConstraint("factory_id", "digest"))
    batches = table("batches", string("source_id"), string("owner"), number("epoch"), string("mode", 20), string("state", 20),
                    number("version"), string("lease", 64), string("updated_at", 40), data("coverage"), string("failure", 96),
                    sa.Column("profile_id", sa.String(96)), sa.Column("region_end", sa.Integer), relation("source_id","sources"),
                    relation("profile_id","profiles"))
    rows = table("rows", string("batch_id"), string("sheet", 128), number("row_no"), string("category", 32),
                 string("machine", 180), data("cells"), data("shifts"), data("issues"), data("decision"), number("version"),
                 relation("batch_id","batches"), sa.UniqueConstraint("factory_id","batch_id","sheet","row_no"))
    previews = table("previews", string("batch_id"), string("fingerprint", 64), data("payload"), string("state", 20),
                     string("actor"), number("base_revision"), relation("batch_id","batches"))
    openings = table("openings", string("demand_id"), string("measure", 96), string("cutoff", 40), string("unit", 24),
                     number("initial"), number("net"), number("version"), string("preview_id"), relation("demand_id","masters"),
                     relation("preview_id","previews"), sa.CheckConstraint("initial >= 0 AND net >= 0"),
                     sa.UniqueConstraint("factory_id", "demand_id", "measure"))
    candidates = table("candidates", string("demand_id"), string("machine_id"), string("mold_id"), string("process_version"),
                       string("source_row"), string("preview_id"), number("sequence"), string("observed_state", 32),
                       relation("demand_id","masters"), relation("machine_id","masters"), relation("mold_id","physical_molds"),
                       relation("process_version","versions"), relation("source_row","rows"), relation("preview_id","previews"),
                       sa.UniqueConstraint("factory_id","source_row","demand_id"))
    corrections = table("corrections", string("opening_id"), number("delta"), number("after_version"), relation("opening_id","openings"),
                        sa.UniqueConstraint("factory_id","opening_id","after_version"))
    receipts = table("receipts", string("actor"), number("epoch"), string("operation_id"), string("fingerprint", 64),
                     string("action", 32), data("result"), string("recorded_at", 40),
                     sa.UniqueConstraint("factory_id","actor","operation_id"))
    audit = table("audit", string("actor"), string("action",32), string("subject"), string("reason",600),
                  string("recorded_at",40), number("revision"))
    sa.Index("ix_injp_master_list", masters.c.factory_id, masters.c.kind, masters.c.code)
    sa.Index("ix_injp_batch_state", batches.c.state, batches.c.updated_at)
    sa.Index("ix_injp_review_rows", rows.c.factory_id, rows.c.batch_id, rows.c.category, rows.c.row_no)
    return {t.name[len(prefix):]: t for t in (factories, masters, versions, physical, links, profiles, sources,
            batches, rows, previews, openings, candidates, corrections, receipts, audit)}
