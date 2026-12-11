from sqlalchemy import Float, select, union_all
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement


class Epoch(FunctionElement):
    """Source timestamps are ISO text, with Shanghai time for legacy values."""

    type = Float()
    inherit_cache = True


def sqlite_timestamp_epoch(value, local_offset):
    # Keep fractional seconds without julianday's rounding at day boundaries.
    zone = (f"CASE WHEN upper(substr({value}, -1)) = 'Z' THEN '+00:00' "
            f"WHEN substr({value}, -6, 1) IN ('+', '-') AND length({value}) >= 25 "
            f"THEN substr({value}, -6) ELSE '{local_offset}' END")
    fraction = (f"CASE WHEN substr({value}, 20, 1) = '.' "
                f"THEN CAST('0' || substr({value}, 20) AS REAL) ELSE 0 END")
    wall_time = f"CASE WHEN length({value}) = 10 THEN {value} || ' 00:00:00' ELSE substr({value}, 1, 19) END"
    return f"(CAST(strftime('%s', ({wall_time}) || ({zone})) AS REAL) + ({fraction}))"


@compiles(Epoch, 'sqlite')
def sqlite_epoch(element, compiler, **kw):
    return sqlite_timestamp_epoch(compiler.process(next(iter(element.clauses)), **kw), '+08:00')


@compiles(Epoch, 'postgresql')
def postgres_epoch(element, compiler, **kw):
    value = compiler.process(next(iter(element.clauses)), **kw)
    return (f"CASE WHEN {value} IS NULL OR {value} = '' THEN NULL "
            f"WHEN {value} ~ '([Zz]|[+-][0-9]{{2}}:[0-9]{{2}})$' THEN CAST(extract(epoch FROM CAST({value} AS timestamptz)) AS double precision) "
            f"ELSE CAST(extract(epoch FROM (CAST({value} AS timestamp) AT TIME ZONE 'Asia/Shanghai')) AS double precision) END")


class StoredEpoch(FunctionElement):
    """Work center timestamps use native datetimes and are stored in UTC."""

    type = Float()
    inherit_cache = True


@compiles(StoredEpoch, 'sqlite')
def sqlite_stored_epoch(element, compiler, **kw):
    return sqlite_timestamp_epoch(compiler.process(next(iter(element.clauses)), **kw), '+00:00')


@compiles(StoredEpoch, 'postgresql')
def postgres_stored_epoch(element, compiler, **kw):
    return f"CAST(extract(epoch FROM {compiler.process(next(iter(element.clauses)), **kw)}) AS double precision)"


def latest_timestamp(*queries):
    # Compare a single projected value so the dialect compiler never has to
    # duplicate correlated source queries inside the timestamp parser.
    candidates = union_all(*queries).subquery()
    at = candidates.c.at
    return select(at).where(at != "").order_by(Epoch(at).desc().nulls_last()).limit(1).scalar_subquery()
