"""Structured escalation rules. Invoice reconciliation consumes these in Phase 3."""

from datetime import date, datetime, timedelta
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.app.modules.identity.authorization import failure

Label = Annotated[str, Field(min_length=1, max_length=120, pattern=r"^[^\x00]+$")]
Metric = Literal["price_increase_pct", "invoice_amount"]
Action = Literal["draft", "review", "publish", "withdraw"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Rule(Input):
    title: Label
    metric: Metric
    operator: Literal[">", ">="]
    threshold: str = Field(pattern=r"^(0|[1-9][0-9]{0,13})(\.[0-9]{1,2})?$")
    currency: Literal["INR"] = "INR"
    route: Literal["manager", "finance_head"]
    department: Label | None = None
    category: Label | None = None
    priority: int = Field(ge=0, le=999, strict=True)
    effective_from: date
    effective_until: date | None = None
    date_basis: Literal["confirmed_invoice_date"] = "confirmed_invoice_date"
    source: Label
    section: Label
    page: int | None = Field(default=None, ge=1, le=99999, strict=True)
    excerpt: str = Field(min_length=1, max_length=4000, pattern=r"^[^\x00]+$")

    @model_validator(mode="after")
    def dates(self) -> Self:
        if self.effective_until and self.effective_until < self.effective_from:
            raise ValueError("End date precedes start date")
        return self

    def scope(self) -> tuple[str, str]:
        return tuple(
            " ".join((v or "").casefold().split()) for v in (self.department, self.category)
        )

    def key(self) -> tuple[str, tuple[str, str], int]:
        return self.metric, self.scope(), self.priority


class Reason(Input):
    reason: str = Field(min_length=3, max_length=300, pattern=r"^[^\x00]+$")


class Draft(Reason):
    rule: Rule
    replaces: UUID | None = None


class Event(BaseModel):
    actor: UUID
    action: Action
    reason: str
    created_at: datetime


class Policy(BaseModel):
    id: UUID
    actor: UUID
    version: int
    rule: Rule
    source_hash: str
    replaces: UUID | None
    status: Literal["draft", "reviewed", "published", "superseded", "withdrawn"]
    valid_until: date | None
    history: list[Event]


class Selection(Input):
    metric: Metric
    invoice_date: date
    department: Label | None = None
    category: Label | None = None


def check_interval(rule: Rule, replaces: UUID | None, policies: dict[UUID, Policy]) -> int:
    version = 1
    if replaces:
        prior = policies.get(replaces)
        if not prior or prior.status != "published" or prior.rule.key() != rule.key():
            raise failure(
                409,
                "INVALID_PREDECESSOR",
                "Choose a published rule with the same scope, metric and priority.",
            )
        if rule.effective_from <= prior.rule.effective_from:
            raise failure(409, "INVALID_START", "A replacement must start after its predecessor.")
        version = prior.version + 1
    for item in policies.values():
        if (
            item.status not in ("published", "superseded")
            or item.id == replaces
            or item.rule.key() != rule.key()
        ):
            continue
        if rule.effective_from <= (item.valid_until or date.max) and item.rule.effective_from <= (
            rule.effective_until or date.max
        ):
            raise failure(
                409,
                "POLICY_OVERLAP",
                "An equally ranked rule covers these dates. Use a new version or change the dates.",
            )
    return version


def apply_replacements(policies: dict[UUID, Policy]) -> None:
    # Derive inclusive historical bounds without changing any published content.
    for item in policies.values():
        if item.status in ("published", "superseded") and item.replaces:
            prior = policies[item.replaces]
            prior.status = "superseded"
            prior.valid_until = min(
                prior.valid_until or date.max, item.rule.effective_from - timedelta(days=1)
            )


def select_policy(query: Selection, policies: dict[UUID, Policy]) -> Policy:
    scope = [" ".join((v or "").casefold().split()) for v in (query.department, query.category)]
    matches = []
    for item in policies.values():
        rule = item.rule
        if item.status not in ("published", "superseded") or rule.metric != query.metric:
            continue
        if not rule.effective_from <= query.invoice_date <= (item.valid_until or date.max):
            continue
        department, category = rule.scope()
        if (department and department != scope[0]) or (category and category != scope[1]):
            continue
        matches.append(((bool(department), bool(category), rule.priority), item))
    if not matches:
        raise failure(404, "NO_POLICY", "No published rule applies. Ask finance for clarification.")
    matches.sort(key=lambda pair: pair[0], reverse=True)
    if len(matches) > 1 and matches[0][0] == matches[1][0]:
        raise failure(409, "AMBIGUOUS_POLICY", "Conflicting rules require finance clarification.")
    return matches[0][1]
