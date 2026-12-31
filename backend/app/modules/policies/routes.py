import hashlib
from collections.abc import Callable
from typing import Annotated, Literal
from uuid import UUID, uuid4

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from backend.app.modules.identity.authorization import authorize, failure

from .domain import (
    Action,
    Draft,
    Event,
    Policy,
    Reason,
    Rule,
    Selection,
    apply_replacements,
    check_interval,
    select_policy,
)
from .schema_v1 import events, versions

Key = Annotated[UUID, Header(alias="Idempotency-Key")]


def load(db: Session, org: UUID) -> dict[UUID, Policy]:
    items = {}
    for row in db.execute(
        sa.select(versions)
        .where(versions.c.organization_id == org)
        .order_by(versions.c.created_at.desc(), versions.c.id)
    ).mappings():
        rule = Rule.model_validate(row.rule)
        items[row.id] = Policy(
            id=row.id,
            actor=row.actor,
            version=row.version,
            rule=rule,
            source_hash=row.source_hash,
            replaces=row.replaces,
            status="draft",
            valid_until=rule.effective_until,
            history=[],
        )
    # Action order is deterministic even when transaction timestamps coincide.
    order = sa.case({"draft": 0, "review": 1, "publish": 2, "withdraw": 3}, value=events.c.action)
    for event in db.execute(
        sa.select(events).where(events.c.organization_id == org).order_by(order)
    ).mappings():
        item = items[event.policy_id]
        item.history.append(Event.model_validate(event))
        item.status = {
            "draft": "draft",
            "review": "reviewed",
            "publish": "published",
            "withdraw": "withdrawn",
        }[event.action]
    apply_replacements(items)
    return items


def change(
    db: Session,
    org: UUID,
    actor: UUID,
    key: UUID,
    action: Action,
    body: Reason,
    ident: UUID | None = None,
) -> Policy:
    db.execute(sa.text("SELECT pg_advisory_xact_lock(hashtextextended(:org,0))"), {"org": str(org)})
    authorize(
        db, org, actor, "policies.draft" if action in ("draft", "withdraw") else "policies.publish"
    )
    items = load(db, org)
    replay = (
        db.execute(sa.select(events).filter_by(organization_id=org, actor=actor, request_key=key))
        .mappings()
        .first()
    )
    if replay:
        previous = items[replay.policy_id]
        same = (
            (previous.rule == body.rule and previous.replaces == body.replaces)
            if isinstance(body, Draft)
            else ident == previous.id
        )
        if not same or replay.action != action or replay.reason != body.reason:
            raise failure(409, "KEY_REUSED", "Request key already used for another change.")
        return previous
    if isinstance(body, Draft):
        ident = uuid4()
        version = check_interval(body.rule, body.replaces, items)
        db.execute(
            versions.insert().values(
                id=ident,
                organization_id=org,
                actor=actor,
                version=version,
                rule=body.rule.model_dump(mode="json"),
                replaces=body.replaces,
                source_hash=hashlib.sha256(body.rule.excerpt.encode()).hexdigest(),
            )
        )
    else:
        if ident not in items:
            raise failure(404, "NOT_FOUND", "Policy unavailable.")
        item = items[ident]
        version = item.version
        if (action == "withdraw") != (item.actor == actor):
            raise failure(
                403,
                "SEPARATION_REQUIRED",
                "Only the author can withdraw. A different finance head must review and publish.",
            )
        if (
            item.status
            not in {
                "review": {"draft"},
                "publish": {"reviewed"},
                "withdraw": {"draft", "reviewed"},
            }[action]
        ):
            raise failure(409, "STALE_POLICY", "Policy status changed. Refresh before continuing.")
        if action in ("review", "publish"):
            check_interval(item.rule, item.replaces, items)
    db.execute(
        events.insert().values(
            id=uuid4(),
            organization_id=org,
            actor=actor,
            policy_id=ident,
            version=version,
            request_key=key,
            action=action,
            reason=body.reason,
        )
    )
    return load(db, org)[ident]


def policy_router(engine: sa.Engine, authenticate: Callable[..., UUID]) -> APIRouter:
    router = APIRouter(prefix="/policies")
    Actor = Annotated[UUID, Depends(authenticate)]

    def snapshot(org: UUID, actor: UUID) -> dict[UUID, Policy]:
        with Session(engine) as db, db.begin():
            db.execute(sa.text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
            authorize(db, org, actor, "policies.read")
            return load(db, org)

    @router.get("")
    def policies(org_id: UUID, actor: Actor) -> list[Policy]:
        return list(snapshot(org_id, actor).values())

    @router.post("/resolve")
    def resolve(org_id: UUID, actor: Actor, body: Selection) -> Policy:
        return select_policy(body, snapshot(org_id, actor))

    @router.post("", status_code=201)
    def draft(org_id: UUID, actor: Actor, key: Key, body: Draft) -> Policy:
        with Session(engine) as db, db.begin():
            return change(db, org_id, actor, key, "draft", body)

    @router.post("/{policy_id}/publish")
    def publish(org_id: UUID, policy_id: UUID, actor: Actor, key: Key, body: Reason) -> Policy:
        with Session(engine) as db, db.begin():
            return change(db, org_id, actor, key, "publish", body, policy_id)

    @router.post("/{policy_id}/{action}")
    def transition(
        org_id: UUID,
        policy_id: UUID,
        action: Literal["review", "withdraw"],
        actor: Actor,
        key: Key,
        body: Reason,
    ) -> Policy:
        with Session(engine) as db, db.begin():
            return change(db, org_id, actor, key, action, body, policy_id)

    return router
