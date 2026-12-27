"""On-demand staff choices for a particular Huakang C warehouse responsibility."""

from sqlalchemy import case, func, or_, select

from app.models.auth import AuthUser
from app.services.auth import build_auth_context, can
from app.services.auth_read_inputs import AuthReadInputs
from app.services.warehouse_operations import FACTORY

BATCH = 100
LIMIT = 50


def choices(db, actor, query, required_role):
    if not actor or not can(actor, 'semi_operations:correct', FACTORY, 'pmc-warehouse'):
        return []
    q = query.strip().lower()
    stmt = select(AuthUser).where(AuthUser.status == 'active')
    if q:
        # Search a name fragment or an exact login. User-entered wildcard characters
        # are literal. Filtering is never a substitute for the permission check below.
        name = func.lower(AuthUser.display_name)
        exact = or_(name == q, func.lower(AuthUser.username) == q)
        stmt = stmt.where(or_(exact, name.contains(q, autoescape=True))).order_by(case((exact, 0), else_=1))
    stmt = stmt.order_by(AuthUser.display_name, AuthUser.id)
    result = []
    offset = 0
    while len(result) < LIMIT:
        users = list(db.scalars(stmt.offset(offset).limit(BATCH)))
        if not users:
            break
        inputs = AuthReadInputs(db, [user.id for user in users])
        for user in users:
            target = build_auth_context(db, user, read_inputs=inputs)
            if all(
                can(target, f'semi_operations:{role}', FACTORY, 'pmc-warehouse')
                for role in ('read', required_role)
            ):
                result.append(dict(id=str(user.id), name=user.display_name, username=user.username))
                if len(result) == LIMIT:
                    break
        if len(users) < BATCH:
            break
        offset += len(users)
    return result
