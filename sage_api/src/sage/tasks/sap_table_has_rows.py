from pydantic import BaseModel

from sage.sap.rfc import RfcError
from sage.tasks.base import Task


class TableHasRowsIn(BaseModel):
    table: str


class TableHasRowsOut(BaseModel):
    has_rows: bool


class TableHasRows(Task):
    """Probe one row of a catalog-confirmed table and retain only its existence."""

    name, Input, Output = "sap.table_has_rows", TableHasRowsIn, TableHasRowsOut

    async def run(self, ctx, data):
        try:
            metadata = await ctx.rfc.call(ctx.system_id, "RFC_READ_TABLE", QUERY_TABLE=data.table, NO_DATA="X")
            field = metadata["FIELDS"][0]["FIELDNAME"]
            if not field:
                raise ValueError("Missing probe field")
            result = await ctx.rfc.call(
                ctx.system_id, "RFC_READ_TABLE", QUERY_TABLE=data.table,
                ROWCOUNT=1, FIELDS=[{"FIELDNAME": field}],
            )
            return TableHasRowsOut(has_rows=bool(result["DATA"]))
        except Exception:
            # RFC and decoding errors may include returned values. The runtime persists exception text.
            raise RfcError("TABLE_PROBE_FAILED", "The table row probe failed.") from None
