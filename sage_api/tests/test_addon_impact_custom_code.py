import re

import pytest

from sage.sap.impact import discover_checks
from sage.sap.impact.base import Component
from sage.sap.rfc import RfcError
from sage.tasks.sap_read_table import ReadTable


@pytest.fixture
def check():
    return next((module for module in discover_checks() if module.NAME == "custom_code"), None)


class IndexedReads:
    """Exercise the check's query keys and projections against small DDIC fixtures."""

    def __init__(self, rows=None, caps=None, failed=None):
        self.rows = rows or {}
        self.caps = caps or {}
        self.failed = failed
        self.calls = []

    async def task(self, task_cls, data):
        assert task_cls is ReadTable and data.where
        self.calls.append(data)
        if data.table == self.failed:
            raise RfcError("AUTH", "Index unavailable")

        def compare(row, condition):
            field, op, value, escape = condition
            if op == "=":
                return row[field] == value
            pattern = re.escape(value.removesuffix("%"))
            if escape:
                pattern = pattern.replace(r"\#", "#").replace("#_", "_")
            return re.fullmatch(pattern + ".*", row[field]) is not None

        groups = [
            re.findall(r"(\w+) (=|LIKE) '([^']*)'(?: ESCAPE '(.)')?", group)
            for group in data.where.replace("(", "").replace(")", "").split(" AND ")
        ]
        assert all(groups), data.where
        matches = [row for row in self.rows.get(data.table, [])
                   if all(any(compare(row, condition) for condition in group) for group in groups)]
        cap = self.caps.get(data.table, len(matches))
        return task_cls.Output(
            rows=[{field: row[field] for field in data.fields} for row in matches[:cap]],
            truncated=len(matches) > cap,
        )


def repo(kind, name, package="Z_CUSTOM", original="DEV"):
    return dict(PGMID="R3TR", OBJECT=kind, OBJ_NAME=name, DEVCLASS=package, SRCSYSTEM=original)


def component(*objects, complete=True, name="ADDON", packages=("ADDON_PKG",)):
    return Component(name, objects, packages, complete)


async def test_discovers_static_references_and_resolves_external_custom_callers(check):
    assert check is not None
    ctx = IndexedReads({
        "WBCROSSGT": [
            dict(OTYPE="ME", NAME=r"/ADD/CL_API\ME:RUN", INCLUDE="ZLOCAL_INC"),
            dict(OTYPE="TY", NAME="/ADD/T_DATA", INCLUDE="ZREPORT"),
            dict(OTYPE="TY", NAME="/ADD/T_DATA", INCLUDE="ZSAP_REPORT"),
            dict(OTYPE="TY", NAME="/ADD/T_DATA", INCLUDE="ZADDON_REPORT"),
        ],
        "D010TAB": [dict(TABNAME="/ADD/T_DATA", MASTER="ZREPORT")],
        "D010INC": [
            dict(INCLUDE="ZLOCAL_INC", MASTER="ZCL_CALLER====================CP"),
            dict(INCLUDE="LZGROUPU02", MASTER="SAPLZGROUP"),
            dict(INCLUDE="/ADD/INC", MASTER="ZREPORT"),
        ],
        "CROSS": [
            dict(TYPE="F", NAME="/ADD/DO", INCLUDE="LZGROUPU02"),
            dict(TYPE="R", NAME="/ADD/INC", INCLUDE="ZSUBMIT"),
            dict(TYPE="F", NAME="/ADD/INC", INCLUDE="ZWRONG_KIND"),
        ],
        "TFDIR": [
            dict(FUNCNAME="/ADD/DO", PNAME="/ADD/SAPLTOOLS", INCLUDE="01"),
            dict(FUNCNAME="Y_DO", PNAME="SAPLZGROUP", INCLUDE="02"),
        ],
        "TADIR": [
            repo("CLAS", "ZCL_CALLER"), repo("FUGR", "ZGROUP"), repo("PROG", "ZREPORT"),
            repo("PROG", "ZSUBMIT"), repo("PROG", "ZWRONG_KIND"),
            repo("PROG", "ZADDON_REPORT", "ADDON_PKG"), repo("PROG", "ZSAP_REPORT", original="SAP"),
        ],
    })
    result = (await check.run(ctx, [
        component(("TABL", "/ADD/T_DATA"), ("CLAS", "/ADD/CL_API"),
                  ("FUGR", "/ADD/TOOLS"), ("PROG", "/ADD/INC")),
    ]))["ADDON"]
    assert result.status == "found" and result.total == 5 and not result.truncated
    assert result.rows == [
        ["CLAS", "ZCL_CALLER", "CLAS", "/ADD/CL_API", "WBCROSSGT"],
        ["FUNC", "Y_DO", "FUNC", "/ADD/DO", "CROSS"],
        ["PROG", "ZREPORT", "PROG", "/ADD/INC", "D010INC"],
        ["PROG", "ZREPORT", "TABL", "/ADD/T_DATA", "D010TAB, WBCROSSGT"],
        ["PROG", "ZSUBMIT", "PROG", "/ADD/INC", "CROSS"],
    ]
    assert {call.table for call in ctx.calls} <= set(check.TABLES)


@pytest.mark.parametrize(("complete", "counts", "failed", "status", "truncated"), [
    (True, {}, None, "none", False),
    (False, {}, None, "not_checked", True),
    (True, {"D010TAB": 0}, None, "not_checked", True),
    (True, {}, "WBCROSSGT", "not_checked", False),
])
async def test_absence_requires_completed_reads(check, complete, counts, failed, status, truncated):
    assert check is not None
    ctx = IndexedReads({"D010TAB": [dict(MASTER="SAPREPORT", TABNAME="ZT")]}, caps=counts, failed=failed)
    result = (await check.run(ctx, [component(("TABL", "ZT"), complete=complete)]))["ADDON"]
    assert result.status == status and result.truncated is truncated
    if status == "not_checked":
        assert result.reason


async def test_cut_reads_preserve_matches_as_a_minimum(check):
    assert check is not None
    ctx = IndexedReads({
        "D010TAB": [dict(TABNAME="ZT", MASTER="ZREPORT"), dict(TABNAME="ZT", MASTER="ZSECOND")],
        "TADIR": [repo("PROG", "ZREPORT")],
    }, caps={"D010TAB": 1})
    result = (await check.run(ctx, [component(("TABL", "ZT"))]))["ADDON"]
    assert result.status == "found" and result.total == 1 and result.truncated
    assert "minimum" in result.reason


async def test_function_pool_table_reference_does_not_identify_a_module(check):
    assert check is not None
    ctx = IndexedReads({
        "D010TAB": [dict(TABNAME="ZT", MASTER="SAPLZGROUP")],
        "TFDIR": [dict(FUNCNAME="Y_DO", PNAME="SAPLZGROUP", INCLUDE="02")],
        "TADIR": [repo("FUGR", "ZGROUP")],
    })
    result = (await check.run(ctx, [component(("TABL", "ZT"))]))["ADDON"]
    assert result.status == "not_checked" and not result.rows
    assert "function pool" in result.reason


async def test_partial_inventory_confirms_external_package_ownership_independently(check):
    ctx = IndexedReads({
        "D010TAB": [
            dict(TABNAME="ZT", MASTER="ZINTERNAL"), dict(TABNAME="ZT", MASTER="ZEXTERNAL"),
        ],
        "TADIR": [repo("PROG", "ZINTERNAL", "UNLISTED_PKG"), repo("PROG", "ZEXTERNAL")],
        "TDEVC": [
            dict(DEVCLASS="UNLISTED_PKG", DLVUNIT="ADDON"), dict(DEVCLASS="Z_CUSTOM", DLVUNIT="HOME"),
        ],
    })
    result = (await check.run(ctx, [component(("TABL", "ZT"), complete=False)]))["ADDON"]
    assert result.status == "found" and result.total == 1 and result.truncated
    assert result.rows == [["PROG", "ZEXTERNAL", "TABL", "ZT", "D010TAB"]]


async def test_split_type_batches_recover_matches_without_marking_a_cut(check):
    ctx = IndexedReads({
        "WBCROSSGT": [
            dict(OTYPE="ME", NAME=r"CL_ADD_A\ME:RUN", INCLUDE="ZCALLER"),
            dict(OTYPE="ME", NAME=r"CL_ADD_B\ME:RUN", INCLUDE="ZCALLER"),
            dict(OTYPE="ME", NAME=r"CLXADDYA\ME:RUN", INCLUDE="YOTHER"),
        ],
        "TADIR": [repo("PROG", "ZCALLER"), repo("PROG", "YOTHER")],
    }, caps={"WBCROSSGT": 1})
    result = (await check.run(ctx, [component(("CLAS", "CL_ADD_B"), ("CLAS", "CL_ADD_A"))]))["ADDON"]
    assert result.status == "found" and result.total == 2 and not result.truncated
    assert [row[3] for row in result.rows] == ["CL_ADD_A", "CL_ADD_B"]


async def test_sample_is_sorted_and_preserves_the_full_count(check):
    callers = [f"ZCALLER_{i:02}" for i in range(52, 0, -1)]
    ctx = IndexedReads({
        "D010TAB": [dict(TABNAME="ZT", MASTER=name) for name in callers],
        "TADIR": [repo("PROG", name) for name in callers],
    })
    result = (await check.run(ctx, [component(("TABL", "ZT"))]))["ADDON"]
    assert result.total == 52 and result.truncated
    assert len(result.rows) == 50
    assert [result.rows[0][1], result.rows[-1][1]] == ["ZCALLER_01", "ZCALLER_50"]


async def test_types_code_cannot_name_leave_no_gap(check):
    async def result(*kinds):
        class Empty:
            async def task(self, task_cls, data):
                return task_cls.Output(rows=[], truncated=False)
        component = Component("ADD", tuple((kind, f"X{kind}") for kind in kinds), ("P",), True)
        return (await check.run(Empty(), (component,)))["ADD"]
    assert (await result("DOMA", "WDCC", "NOTE", "AVAS", "TABL")).status == "none"
    gap = await result("TRAN", "NOTE", "QQQQ")
    assert gap.status == "not_checked" and "QQQQ, TRAN." in gap.reason and "NOTE" not in gap.reason
