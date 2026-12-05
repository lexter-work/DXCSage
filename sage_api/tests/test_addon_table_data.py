import json

import pytest

from sage.sap.impact.base import Component
from sage.sap.rfc import RfcError
from sage.tasks.sap_read_table import ReadTable, ReadTableOut
from sage.workflows.sap_addon_uninstall_guide import AddonInput, SapAddonUninstallGuide
from tests.test_addon_uninstall_guide import world
from tests.test_readiness import Clock, make_ctx


def component(name, *tables, complete=True):
    return Component(name, tuple(("TABL", table) for table in tables), (), complete)


class CatalogContext:
    def __init__(self, check):
        self.check = check
        self.probed = []

    async def task(self, task_cls, data):
        if task_cls is ReadTable:
            assert data.table == "DD02L" and data.fields == ["TABNAME"]
            assert "TABCLASS = 'TRANSP'" in data.where
            assert "AS4LOCAL = 'A'" in data.where and "AS4VERS = '0000'" in data.where
            return ReadTableOut(
                rows=[{"TABNAME": name} for name in ("/NS/A", "ZB", "ZC", "ZD", "ZE")
                      if f"'{name}'" in data.where],
                truncated="'ZCUT'" in data.where,
            )
        assert task_cls in self.check.TASKS
        self.probed.append(data.table)
        if data.table == "/NS/A":
            raise RfcError("TABLE_PROBE_FAILED", "The table row probe failed.")
        return task_cls.Output(has_rows=data.table == "ZB")


async def test_probe_budget_and_coverage(monkeypatch):
    from sage.sap.impact import check_table_data as check

    monkeypatch.setattr(check, "MAX_PROBES", 3)
    ctx = CatalogContext(check)
    results = await check.run(ctx, (
        component("CAP", "ZE", "ZD", "ZC", "ZB", "ZB", "/NS/A", "ZSTRUCT"),
        component("SHARED", "ZB"), component("DENIED", "/NS/A"), component("EMPTY", "ZC"),
        component("PARTIAL", "ZC", complete=False), component("POSITIVE", "ZB", complete=False),
        component("CATALOG_CUT", "ZCUT"), component("SKIPPED", "ZD"),
        Component("NO_TABLES", (("PROG", "ZB"),), (), True),
    ))
    assert ctx.probed == ["/NS/A", "ZB", "ZC"]
    cap = results["CAP"]
    assert cap.status == "found" and cap.total == 1 and cap.rows == [["ZB"]]
    assert cap.truncated and "3" in cap.reason and "minimum" in cap.reason
    assert results["SHARED"].rows == [["ZB"]] and not results["SHARED"].truncated
    assert results["EMPTY"].status == results["NO_TABLES"].status == "none"
    for name in ("DENIED", "PARTIAL", "CATALOG_CUT", "SKIPPED"):
        assert results[name].status == "not_checked" and results[name].truncated
    assert results["POSITIVE"].status == "found" and results["POSITIVE"].truncated
    assert all("logon client" in result.summary for result in results.values())


async def test_workflow_probe_stores_only_existence_and_replays(
    monkeypatch, db, audit, rfc, settings_store, fake_rfc, tmp_path,
):
    world(fake_rfc)
    marker = "fixture_business_value"
    fake_rfc.lengths["DD02L"] = {"TABNAME": 30, "TABCLASS": 8, "AS4LOCAL": 1, "AS4VERS": 4}
    fake_rfc.tables["DD02L"] = [
        {"TABNAME": name, "TABCLASS": kind, "AS4LOCAL": active, "AS4VERS": "0000"}
        for name, kind, active in (("ZT0", "TRANSP", "A"), ("ZT1", "TRANSP", "A"),
                                   ("ZT2", "TRANSP", "A"), ("ZT3", "INTTAB", "A"),
                                   ("ZT4", "TRANSP", "N"), ("OUTSIDE", "TRANSP", "A"))
    ]
    for name in ("ZT0", "ZT1", "ZT2"):
        fake_rfc.lengths[name] = {"ID": 32}
        fake_rfc.tables[name] = [{"ID": marker}, {"ID": "second row"}] if name == "ZT0" else []
    read = fake_rfc._read

    def deny(params):
        if params["QUERY_TABLE"] == "ZT2" and not params.get("NO_DATA"):
            raise RfcError("AUTH", marker)
        return read(params)

    monkeypatch.setattr(fake_rfc, "_read", deny)
    ctx = await make_ctx(db, audit, rfc, settings_store, tmp_path, Clock())
    workflow, data = SapAddonUninstallGuide(), AddonInput(system_name="TS3", components=["GBX01HR5"])
    out = await workflow.run(ctx, data)
    check = next(check for check in out.impact_checks if check.name == "table_data")
    result = check.components["GBX01HR5"]
    assert result.rows == [["ZT0"]] and result.truncated and "1" in result.reason
    probes = [p for _, p in fake_rfc.calls if p.get("QUERY_TABLE", "").startswith("ZT") and not p.get("NO_DATA")]
    assert [p["QUERY_TABLE"] for p in probes] == ["ZT0", "ZT1", "ZT2"]
    assert all(p["ROWCOUNT"] == 1 and p["FIELDS"] == [{"FIELDNAME": "ID"}] for p in probes)
    steps = await db.fetchall("SELECT * FROM tool_steps ORDER BY seq")
    successful_outputs = [json.loads(s["output"]) for s in steps if s["name"] == "sap.table_has_rows" and s["status"] == "ok"]
    assert successful_outputs == [{"has_rows": True}, {"has_rows": False}]
    audit_rows = await db.fetchall("SELECT detail FROM audit_log")
    assert marker not in out.model_dump_json()
    assert all(marker not in str(dict(row)) for row in [*steps, *audit_rows])

    def unexpected_read(params):
        pytest.fail(f"Replay unexpectedly read {params['QUERY_TABLE']}")

    monkeypatch.setattr(fake_rfc, "_read", unexpected_read)
    ctx._seq = 0
    assert (await workflow.run(ctx, data)).model_dump() == out.model_dump()
