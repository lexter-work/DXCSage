"""Find roles referencing add-on transactions and count their valid assignments."""
from bisect import bisect_left
from collections import deque
from datetime import date
from typing import Literal

from pydantic import BaseModel

from sage.sap.impact.base import Component, Impact, any_value
from sage.sap.rfc import RfcError
from sage.tasks.base import Task

NAME = "roles_and_users"
TITLE = "Roles and users"
HEADERS = ("Role", "Users with valid assignments")
TABLES = ("AGR_TCODES", "AGR_1251", "AGR_USERS")

_BATCH_SIZE = 20
_AUTH_FILTER = "OBJECT = 'S_TCODE' AND FIELD = 'TCD' AND DELETED = ' '"
_WILDCARDS = "( LOW LIKE '%*%' OR HIGH LIKE '%*%' )"
_today = date.today


class FindRolesIn(BaseModel):
    table: Literal["AGR_TCODES", "AGR_1251"]
    where: str
    wildcard_tcodes: tuple[str, ...] = ()


class FindRolesOut(BaseModel):
    roles: list[str]
    truncated: bool


def _matches_wildcard(tcodes: tuple[str, ...], low: str, high: str) -> bool:
    prefix, wildcard, _ = low.partition("*")
    index = bisect_left(tcodes, prefix)
    if index == len(tcodes):
        return False
    candidate = tcodes[index]
    if wildcard:
        return candidate.startswith(prefix)
    # A wildcard upper bound includes every code that starts with its prefix.
    end_prefix = high.split("*", 1)[0]
    return candidate[:len(end_prefix)] <= end_prefix


class FindTransactionRoles(Task):
    """Store role names from the filtered menu or authorization rows."""
    name, Input, Output = "sap.impact_find_transaction_roles", FindRolesIn, FindRolesOut

    async def run(self, ctx, data):
        fields = ["AGR_NAME", "LOW", "HIGH"] if data.wildcard_tcodes else ["AGR_NAME"]
        result = await ctx.rfc.read_table(ctx.system_id, data.table, fields, data.where)
        roles = {row["AGR_NAME"] for row in result.rows
                 if not data.wildcard_tcodes or _matches_wildcard(data.wildcard_tcodes, row["LOW"], row["HIGH"])}
        return FindRolesOut(roles=sorted(roles), truncated=result.truncated)


class AssignmentDateIn(BaseModel):
    pass


class AssignmentDateOut(BaseModel):
    day: date


class AssignmentDate(Task):
    """Record one server-local calendar date for all batches and workflow replays."""
    name, Input, Output = "sap.impact_assignment_date", AssignmentDateIn, AssignmentDateOut

    async def run(self, ctx, data):
        return AssignmentDateOut(day=_today())


class CountAssignmentsIn(BaseModel):
    roles: list[str]
    day: date


class CountAssignmentsOut(BaseModel):
    counts: dict[str, int]
    truncated: bool


class CountValidAssignments(Task):
    """Keep SAP usernames inside the task and return aggregate counts only."""
    name, Input, Output = "sap.impact_count_valid_assignments", CountAssignmentsIn, CountAssignmentsOut

    async def run(self, ctx, data):
        day = data.day.strftime("%Y%m%d")
        role_filter = any_value("AGR_NAME", data.roles)
        try:
            result = await ctx.rfc.read_table(
                ctx.system_id, "AGR_USERS", ["AGR_NAME", "UNAME"],
                f"FROM_DAT <= '{day}' AND TO_DAT >= '{day}' AND ( {role_filter} )",
            )
            if result.truncated:
                return CountAssignmentsOut(counts={}, truncated=True)
            users_by_role: dict[str, set[str]] = {role: set() for role in data.roles}
            for row in result.rows:
                if row["UNAME"]:
                    users_by_role[row["AGR_NAME"]].add(row["UNAME"])
            return CountAssignmentsOut(counts={role: len(users) for role, users in users_by_role.items()}, truncated=False)
        except Exception:
            # The workflow persists error text too. RFC and parsing errors may include raw row data.
            raise RfcError("ASSIGNMENT_READ", "Could not read or count valid assignments in AGR_USERS.") from None


TASKS = (FindTransactionRoles, AssignmentDate, CountValidAssignments)


async def _read_batches(ctx, task, make_input, keys):
    """Retry capped batches with smaller key sets, preserving stable task order."""
    pending = deque(keys[i:i + _BATCH_SIZE] for i in range(0, len(keys), _BATCH_SIZE))
    while pending:
        batch = pending.popleft()
        result = await ctx.task(task, make_input(batch))
        if result.truncated and len(batch) > 1:
            midpoint = len(batch) // 2
            pending.appendleft(batch[midpoint:])
            pending.appendleft(batch[:midpoint])
        else:
            yield batch, result


def _menu_query(tcodes):
    return FindRolesIn(table="AGR_TCODES", where=f"TYPE = 'TR' AND ( {any_value('TCODE', tcodes)} )")


def _authorization_query(tcodes):
    ranges = []
    for code in tcodes:
        quoted = code.replace("'", "''")
        ranges.append(f"( LOW <= '{quoted}' AND HIGH >= '{quoted}' )")
    matches = " OR ".join([any_value("LOW", tcodes), *ranges])
    return FindRolesIn(table="AGR_1251", where=f"{_AUTH_FILTER} AND NOT {_WILDCARDS} AND ( {matches} )")


async def _find_roles(ctx, tcodes):
    roles, cut = set(), set()
    if tcodes:
        for make_input, table in ((_menu_query, "AGR_TCODES"), (_authorization_query, "AGR_1251")):
            async for _, result in _read_batches(ctx, FindTransactionRoles, make_input, tcodes):
                roles.update(result.roles)
                if result.truncated:
                    cut.add(table)
        patterns = await ctx.task(FindTransactionRoles, FindRolesIn(
            table="AGR_1251", where=f"{_AUTH_FILTER} AND {_WILDCARDS}", wildcard_tcodes=tcodes,
        ))
        roles.update(patterns.roles)
        if patterns.truncated:
            cut.add("AGR_1251")
    return roles, cut


async def run(ctx, components: tuple[Component, ...]) -> dict[str, Impact]:
    findings = {}
    for component in components:
        tcodes = tuple(sorted({name for kind, name in component.objects if kind == "TRAN" and name}))
        findings[component.name] = await _find_roles(ctx, tcodes)

    counts: dict[str, int | None] = {}
    all_roles = sorted({role for roles, _ in findings.values() for role in roles})
    if all_roles:
        as_of = await ctx.task(AssignmentDate, AssignmentDateIn())
        async for batch, result in _read_batches(
            ctx, CountValidAssignments, lambda roles: CountAssignmentsIn(roles=roles, day=as_of.day), all_roles,
        ):
            counts.update(result.counts if not result.truncated else {role: None for role in batch})

    impacts = {}
    for component in components:
        roles, cut = findings[component.name]
        reasons = []
        if not component.objects_complete:
            reasons.append("The add-on transaction inventory is incomplete.")
        if cut:
            reasons.append(f"SAP reached the row cap in {', '.join(sorted(cut))}.")
        if roles and reasons:
            reasons.append("The role total is a minimum.")
        if any(counts[role] is None for role in roles):
            reasons.append("SAP reached the AGR_USERS row cap. Affected user counts are unavailable.")
        if roles:
            impacts[component.name] = Impact(
                status="found", total=len(roles), rows=[[role, counts[role]] for role in sorted(roles)],
                summary=f"{len(roles)} matching role(s), {sum(1 for role in roles if counts[role])} with users.",
                truncated=bool(reasons), reason=" ".join(reasons), high=any(counts[role] for role in roles),
            )
        elif reasons:
            impacts[component.name] = Impact(status="not_checked", truncated=True, reason=" ".join(reasons))
        else:
            impacts[component.name] = Impact(status="none", summary="No matching roles found.")
    return impacts
