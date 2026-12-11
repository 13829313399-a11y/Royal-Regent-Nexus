"""Allowlisted business events for an already authorized page or entry."""

from collections import defaultdict

from sqlalchemy import and_, case, exists, false, func, inspect, literal, or_, select, tuple_, union_all
from sqlalchemy.orm import aliased

from app.models.auth import AuthAccessRequest, AuthPasswordResetRequest, AuthRegistrationRequest, AuthUser, SystemNotification
from app.models.carton_procurement import CartonAuditEvent, CartonSupplier
from app.models.carton_supplier_portal import SupplierShipment
from app.models.internal_quote import InternalQuote, InternalQuoteAuditLog, InternalQuoteSection
from app.models.molding_sample import MoldingSampleAuditLog, MoldingSampleNotification, MoldingSampleOrder, MoldingSampleProblem
from app.models.position_review import PositionReview, PositionReviewEvent
from app.services.auth import ALLOWED_FACTORY_IDS, can
from app.services.business_authz import has_permission_for_departments
from app.services.internal_quote import ALL_QUOTE_DEPARTMENTS, SECTION_NAMES
from app.services.molding_sample import has_notification_scope_permission, notification_module_permission
from app.services.work_center.registry import PayloadValue, expr, key, problem_audit_matches, shipment_audit_matches
from app.services.work_center.timestamps import Epoch


def value(column):
    return func.nullif(func.trim(column), "")


def with_comment(summary, comment):
    return expr(summary) + func.coalesce(literal("：") + func.substr(value(comment), 1, 160), "")


def event(group, subject, source, identifier, occurred, summary, *, actor=None, kind="action"):
    return select(key(group, subject).label("subject"), key(source, identifier).label("id"),
                  expr(occurred).label("occurred"), expr(summary).label("summary"),
                  expr(actor).label("actor_name"), expr(kind).label("kind"))


def molding_events(ids):
    a, o = MoldingSampleAuditLog, MoldingSampleOrder
    changed = and_(a.from_status != "", a.to_status != "", a.from_status != a.to_status)
    summary = case((changed, literal("将状态从「") + a.from_status + "」变更为「" + a.to_status + "」"), else_=a.action)
    yield event("molding", a.order_id, "molding_audit", a.id, a.created_at,
                with_comment(summary, case((a.to_status == "已驳回", a.reason))), actor=a.actor_name,
                kind=case((a.from_status == "", "created"), (changed, "status"), else_="action")).where(a.order_id.in_(ids))
    yield event("molding", o.id, "molding_created", o.id, o.created_at, "创建了啤办单", kind="created").where(
        o.id.in_(ids), ~exists(select(a.id).where(a.order_id == o.id)))


def problem_events(pairs):
    p, a = MoldingSampleProblem, MoldingSampleAuditLog
    def scope():
        return tuple_(p.order_id, p.id).in_(pairs)

    yield event("problem", p.id, "problem_audit", a.id, a.created_at,
                case((a.reason.endswith(" -> 已解决"), "将生产问题标记为已解决"), else_="将生产问题标记为待处理"),
                actor=a.actor_name, kind="status").select_from(p).join(a, problem_audit_matches(p, a)).where(scope())
    yield event("problem", p.id, "problem_created", p.id, p.created_at,
                with_comment("反馈了生产问题", p.description), actor=p.reported_by, kind="created").where(scope())
    yield event("problem", p.id, "problem_resolved", p.id, p.resolved_at, "生产问题已解决", kind="status").where(
        scope(), value(p.resolved_at).is_not(None),
        ~exists(select(a.id).where(problem_audit_matches(p, a), a.reason.endswith(" -> 已解决"))))


QUOTE_REVIEW = {
    "approve": "通过了", "approve_na": "批准免填", "reject": "驳回了", "reopen": "重新打开了",
    "whole_review_approve_section": "通过了", "whole_review_reject_section": "驳回了",
}
QUOTE_DECISIONS = {
    "whole_review_approve": "通过了整批报价", "whole_review_reject": "驳回了整批报价",
    "final_approve": "通过了最终报价", "final_reject": "驳回了最终报价",
}
QUOTE_SECTION_ACTIONS = {"submit": "提交了", "save": "填写了", "withdraw": "撤回了", "request_na": "申请免填", **QUOTE_REVIEW}
QUOTE_ACTIONS = {
    "create": "创建了报价", "clone": "复制并创建了报价", "header_edit": "更新了报价资料",
    "whole_review_submit": "提交了整批报价审核", "whole_review_withdraw": "撤回了整批报价审核",
    "final_submit": "提交了最终报价审核", "direct_issue": "发布了报价成果", "archive": "归档了报价",
    "restore": "恢复了报价", **QUOTE_DECISIONS,
}


def quote_events(ids, user):
    a, s, q = InternalQuoteAuditLog, InternalQuoteSection, InternalQuote
    factories = [factory for factory in ALLOWED_FACTORY_IDS if has_permission_for_departments(
        user, "internal_quote:timeline_read", factory, ALL_QUOTE_DEPARTMENTS)]
    audit_scope = and_(q.factory_id.in_(factories), or_(a.factory_id == q.factory_id, a.factory_id == ""))
    department = case(SECTION_NAMES, value=a.department, else_="部门")
    section_summary = case(QUOTE_SECTION_ACTIONS, value=a.action, else_="更新了") + department + "报价"
    summary = case((a.action.in_(QUOTE_ACTIONS), case(QUOTE_ACTIONS, value=a.action)), else_=section_summary)
    review = a.action.in_((*QUOTE_REVIEW, *QUOTE_DECISIONS))
    if factories:
        yield event("internal_quote", a.quote_id, "quote_audit", a.id, a.created_at,
                    with_comment(summary, case((review, a.reason))), actor=a.actor_name,
                    kind=case((a.action.in_(("create", "clone")), "created"), (review, "status"), else_="action")
                    ).select_from(a).join(q, q.id == a.quote_id).where(
                        q.id.in_(ids), audit_scope, a.action.in_((*QUOTE_ACTIONS, *QUOTE_SECTION_ACTIONS)))
    created_audit = exists(select(a.id).where(a.quote_id == q.id, audit_scope, a.action.in_(("create", "clone")))) if factories else false()
    yield event("internal_quote", q.id, "quote_created", q.id, q.created_at, "创建了报价", actor=q.created_by_name,
                kind="created").where(q.id.in_(ids), ~created_audit)
    department = func.coalesce(value(s.department_name), case(SECTION_NAMES, value=s.department, else_="部门")) + "报价"
    reviewed = with_comment(case((s.status == "rejected", "驳回了"), (s.status == "approved", "通过了"),
                                 else_="审核了") + department, s.review_comment)
    for source, at, actor, summary, kind, audit_actions in (
        ("quote_filled", s.filled_at, s.filled_by, literal("填写了") + department, "action", ("save", "submit")),
        ("quote_submitted", s.submitted_at, s.submitted_by, literal("提交了") + department, "action", ("submit", "whole_review_lock_section")),
        ("quote_reviewed", s.reviewed_at, s.reviewed_by, reviewed, "status", tuple(QUOTE_REVIEW)),
    ):
        covered = exists(select(a.id).where(a.quote_id == s.quote_id, audit_scope, a.department == s.department,
                                          a.action.in_(audit_actions), Epoch(a.created_at) >= Epoch(at))) if factories else false()
        yield event("internal_quote", s.quote_id, source, s.id, at, summary, actor=actor, kind=kind
                    ).select_from(s).join(q, q.id == s.quote_id).where(q.id.in_(ids), s.is_required.is_(True), value(at).is_not(None), ~covered)


def position_description(origin, original, declared, action=None):
    label = case((origin == "employee", "员工自报"), else_="管理员发起") if action is None else expr(action)
    transition = func.coalesce(value(original), "未记录") + " → " + func.coalesce(value(declared), "未填写")
    return label + "：" + transition


def position_events(ids, user, audit_available):
    a, r, u = PositionReviewEvent, PositionReview, AuthUser
    decisions = {"returned": "退回了岗位核对", "applied": "确认了岗位与权限", "withdrawn": "撤回了岗位申报", "invalidated": "岗位申报已失效"}
    when_audit_visible = false()
    if audit_available:
        def historical(field):
            return PayloadValue(a.after_json, literal(field))

        old_org, old_dept = historical("declaration.org_unit_id"), historical("declaration.department_code")
        visible = or_(r.user_id == user.id,
            and_(old_org == PayloadValue(r.declared_snapshot_json, literal("org_unit_id")),
                 old_dept == PayloadValue(r.declared_snapshot_json, literal("department_code"))))
        origin = func.coalesce(historical("origin"), r.origin)
        original, requested = historical("base_official.position"), historical("declaration.position")
        pending = position_description(origin, original, requested)
        edited = position_description(origin, original, requested, "更新了岗位申报")
        resubmitted = position_description(origin, original, requested, "补充并重提岗位申报")
        decision_event = a.event_type.in_(decisions)
        summary = case((decision_event, case(decisions, value=a.event_type)), (a.event_type == "admin_resumed", "重新发起了岗位核对"),
                       (a.event_type == "resubmitted", resubmitted), (a.event_type == "edited", edited), else_=pending)
        comment = case((decision_event, func.coalesce(value(a.comment), historical("review_comment"))))
        yield event("position_reviews", a.review_id, "position_audit", a.id, a.created_at, with_comment(summary, comment),
                    actor=u.display_name, kind=case((a.event_type == "submitted", "created"), (decision_event, "status"), else_="action")
                    ).select_from(a).join(r, r.id == a.review_id).outerjoin(u, u.id == a.actor_id).where(a.review_id.in_(ids), visible)
        when_audit_visible = exists(select(a.id).where(a.review_id == r.id, visible))
    decision = r.status.in_(decisions)
    declared = position_description(r.origin, PayloadValue(r.base_official_snapshot_json, literal("position")),
                                    PayloadValue(r.declared_snapshot_json, literal("position")))
    yield event("position_reviews", r.id, "position_record", r.id,
                func.coalesce(value(r.decision_at), value(r.updated_at), value(r.last_submitted_at), r.created_at),
                case((decision, with_comment(case(decisions, value=r.status), r.review_comment)), else_=declared),
                actor=u.display_name, kind=case((decision, "status"), else_="created")
                ).select_from(r).outerjoin(u, u.id == case((decision, r.reviewer_user_id), else_=r.initiator_user_id)).where(
                    r.id.in_(ids), ~when_audit_visible)


SHIPMENT_ACTIONS = {
    "SUPPLIER_SHIPMENT_CREATED": "供应商送货单已发出", "SUPPLIER_SHIPMENT_RECEIVED": "仓库已核实送货",
    "SUPPLIER_SHIPMENT_NOT_RECEIVED": "仓库反馈未收到货物", "SUPPLIER_SHIPMENT_RECEIPT_REVERSED": "验收已冲销，等待更正",
    "SUPPLIER_SHIPMENT_RECEIPT_LINKED": "送货单已关联收料单", "SUPPLIER_SHIPMENT_LINE_LINKED": "无单明细已关联正式订单",
    "SUPPLIER_SHIPMENT_DEFERRED": "货物暂未到达，继续待收料", "SUPPLIER_SHIPMENT_NON_ARRIVAL_REOPENED": "未到货反馈已更正，重新待收料",
    "RECEIPT_CONFIRMED": "收料已确认入库", "RECEIPT_REVERSED": "验收已冲销，等待更正",
}


def shipment_events(ids):
    s, a, other = SupplierShipment, CartonAuditEvent, aliased(CartonAuditEvent)
    # Receipt reversal writes both a receipt and a shipment audit in one transaction.
    duplicate_reversal = and_(a.event_type == "RECEIPT_REVERSED", exists(select(other.id).where(
        other.factory_id == s.factory_id, other.entity_type == "supplier_shipment", other.entity_id == s.id,
        other.event_type == "SUPPLIER_SHIPMENT_RECEIPT_REVERSED",
        PayloadValue(other.detail_json, literal("receipt_id")) == a.entity_id)).correlate(s, a))
    yield event("carton_supplier", s.id, "shipment_audit", a.id, a.created_at,
                with_comment(case(SHIPMENT_ACTIONS, value=a.event_type), PayloadValue(a.detail_json, literal("reason"))), actor=a.actor_name,
                kind=case((a.event_type == "SUPPLIER_SHIPMENT_CREATED", "created"), else_="status")
                ).select_from(s).join(a, shipment_audit_matches(s, a)).where(s.id.in_(ids), ~duplicate_reversal)
    yield event("carton_supplier", s.id, "shipment_created", s.id, s.created_at, SHIPMENT_ACTIONS["SUPPLIER_SHIPMENT_CREATED"],
                actor=CartonSupplier.supplier_name, kind="created").select_from(s).outerjoin(
                    CartonSupplier, and_(CartonSupplier.id == s.supplier_id, CartonSupplier.factory_id == s.factory_id)).where(
                        s.id.in_(ids), ~exists(select(a.id).where(shipment_audit_matches(s, a), a.event_type == "SUPPLIER_SHIPMENT_CREATED")))


def account_events(group, ids, model):
    r, u = model, AuthUser
    registration = model is AuthRegistrationRequest
    name = func.coalesce(value(r.display_name), value(r.username))
    kind = "注册" if registration else "密码重置"
    yield event(group, r.id, group + "_submitted", r.id, r.submitted_at, f"提交了{kind}申请", actor=name, kind="created").where(r.id.in_(ids))
    reviewed_at = r.reviewed_at if registration else case((r.status == "rejected", r.rejected_at), else_=r.approved_at)
    approved = "管理员已批准注册申请" if registration else "管理员已批准，等待申请人在原浏览器领取并完成密码重置"
    decision = case((r.status == "rejected", f"管理员已驳回{kind}申请"), else_=approved)
    yield event(group, r.id, group + "_reviewed", r.id, func.coalesce(value(reviewed_at), r.updated_at),
                with_comment(decision, r.review_comment), actor=u.display_name, kind="status"
                ).select_from(r).outerjoin(u, u.id == r.reviewer_user_id).where(
                    r.id.in_(ids), or_(r.status.in_(("approved", "rejected", "completed")),
                                       and_(r.status == "expired", value(reviewed_at).is_not(None))))
    if not registration:
        yield event(group, r.id, "password_reset_completed", r.id, r.completed_at, "申请人已完成密码重置", actor=name, kind="status").where(
            r.id.in_(ids), r.status == "completed")
        yield event(group, r.id, "password_reset_expired", r.id, r.updated_at, "密码重置申请已过期", kind="status").where(
            r.id.in_(ids), r.status == "expired")


def notice_events(db, group, ids, user):
    if group == "molding_notice":
        n = MoldingSampleNotification
        o = MoldingSampleOrder
        scope = tuple_(n.order_id, n.id).in_(ids)
        recipients = db.execute(select(n.id, n.factory_id, n.target_module, n.target_role).where(scope)).all()
        visible = n.id.in_([row.id for row in recipients if has_notification_scope_permission(
            user, notification_module_permission(row.target_module), row) and (
                row.target_module == "production_molding_sample_task" or has_notification_scope_permission(
                    user, "molding_sample:notification_read", row))])
        summary = case((and_(n.event_type == "生产完成回传", o.status != "已完成"), "历史完成回传已撤回"),
                       (visible, func.coalesce(value(n.message), value(n.title), n.event_type)), else_=n.title)
        yield event(group, n.id, group, n.id, n.created_at, summary, actor=case((visible, n.actor_name)), kind="status"
                    ).select_from(n).join(o, o.id == n.order_id).where(scope)
        return
    n, r = SystemNotification, AuthAccessRequest
    if group == "identity_approval":
        yield event(group, n.id, group, n.id, func.coalesce(value(r.updated_at), n.created_at),
                    case((r.lifecycle_state == "scheduled", "职位与权限调整已通过审核，等待生效"),
                         (r.lifecycle_state == "applied", "职位与权限调整已生效"),
                         (r.lifecycle_state == "rejected", "职位与权限调整已驳回"), (r.lifecycle_state == "cancelled", "职位与权限调整已取消"),
                         else_=func.coalesce(value(n.message), n.title)), kind="status").select_from(n).join(
                            r, r.id == PayloadValue(n.payload_json, literal("change_id"))).where(n.id.in_(ids), n.type == "identity_change_submitted")
    elif group == "identity":
        yield event(group, n.id, group, n.id, n.created_at, func.coalesce(value(n.message), n.title), kind="status").where(
            n.id.in_(ids), n.type == "identity_changed")
    else:
        scope = and_(n.type == "internal_quote", tuple_(PayloadValue(n.payload_json, literal("quote_id")), n.id).in_(ids))
        targets = db.execute(select(n.id, n.target_permission, n.target_factory_id, n.target_department).where(
            scope, n.target_user_id == "", n.target_permission != "")).all()
        broadcasts = [target.id for target in targets if target.target_factory_id and target.target_department and can(
            user, target.target_permission, target.target_factory_id, target.target_department)]
        visible = or_(n.target_user_id == user.id, n.id.in_(broadcasts))
        yield event(group, n.id, group, n.id, n.created_at,
                    case((visible, func.coalesce(value(n.message), n.title)), else_=n.title), kind="status").where(scope)


def subject(row):
    module, stage, entity = row["module"], row["stage"], row["entity_id"]
    prefix, _, source_id = stage.partition(":")
    if module == "molding" and prefix == "problem":
        return "problem", source_id, (entity, source_id)
    if module in {"molding", "internal_quote"} and prefix == "info":
        return module + "_notice", source_id, (entity, source_id)
    if module == "account_requests":
        return prefix if prefix == "registration" else "password_reset", entity, entity
    if module == "identity" and stage == "identity_approval":
        return stage, entity, entity
    return module, entity, entity


def source_events(db, rows, user):
    grouped = defaultdict(set)
    for row in rows:
        group, _, identifier = subject(row)
        grouped[group].add(identifier)
    queries = []
    for group, ids in grouped.items():
        builder = {"molding": molding_events, "problem": problem_events, "carton_supplier": shipment_events}.get(group)
        if builder:
            queries.extend(builder(ids))
        elif group == "internal_quote":
            queries.extend(quote_events(ids, user))
        elif group == "position_reviews":
            queries.extend(position_events(ids, user, inspect(db.connection()).has_table(PositionReviewEvent.__tablename__)))
        elif group in {"registration", "password_reset"}:
            queries.extend(account_events(group, ids, AuthRegistrationRequest if group == "registration" else AuthPasswordResetRequest))
        else:
            queries.extend(notice_events(db, group, ids, user))
    sources = union_all(*queries).subquery("business_events")
    return select(sources, Epoch(sources.c.occurred).label("epoch")).where(value(sources.c.summary).is_not(None)).subquery()


def latest_by_subject(db, rows, user):
    if not rows:
        return {}
    sources = source_events(db, rows, user)
    ranked = select(sources, func.row_number().over(partition_by=sources.c.subject,
        order_by=(sources.c.epoch.desc().nulls_last(), sources.c.id.desc())).label("rank")).subquery()
    return {row["subject"]: row for row in db.execute(select(ranked).where(ranked.c.rank == 1)).mappings()}
