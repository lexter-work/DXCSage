import pytest

from sage.fix_steps import fix_steps

SYSTEM = {"sid": "TS3", "client": "810", "rfc_user": "RFCU", "ashost": "sap.example.test", "sysnr": "02"}


def steps(kind, status="fail", key="ZFM_X", message="", rows=(), group="ZFG_A"):
    return fix_steps(kind, key, key, group, status, message, SYSTEM, list(rows))


def text(found):
    return " ".join(f"{s['title']} {s['text']}" for s in found)


def row(status, obj="", value=""):
    return {"object": obj, "field": "ACTVT" if obj else "", "value": value, "status": status}


@pytest.mark.parametrize("kind", ["reachable", "login", "fm_exists", "fm_authorized", "table_readable",
                                  "setting", "ssh_login", "file_readable", "auth_coverage"])
def test_every_check_that_can_fail_has_numbered_steps_that_end_in_a_recheck(kind):
    found = steps(kind, rows=[row("missing", "S_X", "03")])
    assert len(found) >= 2 and all(s["title"] and s["text"] for s in found)
    assert "Run health check" in text(found[-1:])


@pytest.mark.parametrize("status", ["pass", "blocked", None])
def test_no_guide_when_there_is_nothing_to_do_here(status):
    assert steps("fm_exists", status) == []


def test_unfollowed_calls_are_listed_and_traced():
    found = text(steps("auth_coverage", "warn", rows=[row("granted", "S_X", "03"), row("review", value="ZFM_X: JOB_OPEN (SAP standard, not followed)")]))
    assert "ZFM_X: JOB_OPEN" in found and "STAUTHTRACE" in found and "RFCU" in found
    assert "security team" not in found


def test_missing_values_are_requested_and_a_missing_scanner_is_explained():
    missing = text(steps("auth_coverage", rows=[row("missing", "S_DEVELOP", "03")]))
    assert "S_DEVELOP ACTVT = 03" in missing and "Copy request for security" in missing and "PFCG" in missing
    no_scan = text(steps("auth_coverage", "warn", message="... inside the function modules are not listed: not found"))
    assert "ZFM_AUTH_REQ_LIST" in no_scan


def test_function_module_steps_use_this_system():
    exists = text(steps("fm_exists"))
    assert all(w in exists for w in ("TS3", "sap.example.test", "02", "TFDIR", "Remote-Enabled", "Activate"))
    assert "S_RFC" in text(steps("fm_authorized"))
    assert "SUSR_USER_AUTH_FOR_OBJ_GET" in text(steps("fm_authorized", "warn", message="cannot verify S_RFC (ABAP): x"))
