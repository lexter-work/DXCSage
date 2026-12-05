"""Inputs, bounded results and shared SAP reads for add-on impact checks."""
from collections import deque
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from sage.tasks.sap_read_table import ReadTable, ReadTableIn

MAX_ROWS = 50


@dataclass(frozen=True)
class Component:
    name: str
    objects: tuple[tuple[str, str], ...]
    packages: tuple[str, ...]
    objects_complete: bool


class Impact(BaseModel):
    status: Literal["found", "none", "not_checked"]
    summary: str = ""
    total: int = Field(default=0, ge=0)
    rows: list[list[str | int | float | bool | None]] = Field(default_factory=list)
    truncated: bool = False
    reason: str = ""
    high: bool = False        # set by a check whose weight depends on the finding, when this one alone makes the risk high

    @model_validator(mode="after")
    def limit_rows(self):
        self.truncated = self.truncated or self.total > len(self.rows) or len(self.rows) > MAX_ROWS
        self.rows = self.rows[:MAX_ROWS]
        return self


class CheckResult(BaseModel):
    name: str
    title: str
    headers: tuple[str, ...]
    components: dict[str, Impact]

    @model_validator(mode="after")
    def validate_rows(self):
        if any(len(row) != len(self.headers) for impact in self.components.values() for row in impact.rows):
            raise ValueError(f"Impact check {self.name} returned a row that does not match its headers")
        return self


def any_value(field: str, values) -> str:
    escaped = (value.replace("'", "''") for value in values)
    return " OR ".join(f"{field} = '{value}'" for value in escaped)


async def read_all(ctx, table: str, fields: list[str], key: str, values: list[str], size: int,
                   where: str = "") -> tuple[list[dict], list[str]]:
    """Read keys in batches and split truncated reads. Return rows and keys still cut on their own."""
    rows, cut = [], []
    todo = deque(values[i:i + size] for i in range(0, len(values), size))
    while todo:
        batch = todo.popleft()
        clause = any_value(key, batch)
        found = await ctx.task(ReadTable, ReadTableIn(table=table, fields=fields,
                                                      where=f"{where} AND ( {clause} )" if where else clause))
        if found.truncated and len(batch) > 1:
            middle = len(batch) // 2
            todo.appendleft(batch[middle:])
            todo.appendleft(batch[:middle])
            continue
        rows.extend(found.rows)
        if found.truncated:
            cut.extend(batch)
    return rows, cut
