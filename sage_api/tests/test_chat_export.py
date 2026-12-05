import json

from sage.chat_export import _call, replaced_calls


def call(i, comps, classified=False, status="ok"):
    data = {"components": comps, **({"classifications": [{"component": comps[0]}]} if classified else {})}
    return {"id": i, "workflow": "sap_addon_uninstall_guide", "system_id": 1, "status": status, "input": json.dumps(data)}


def test_only_an_unclassified_call_that_was_run_again_with_a_classification_is_replaced():
    calls = [call(1, ["a", "B"]), call(2, ["C"]), call(3, ["B", "A"], True), call(4, ["C"], True, "error"), call(5, ["B", "A"])]
    assert replaced_calls(calls) == {1}


def test_legacy_orders_are_omitted_from_raw_export_fallback():
    c = call(1, ["NXI"], status="error")
    c.update(run_id=1, analysis=None, output=json.dumps({"components": [{"component": "NXI", "work_order": "LEGACY ORDER"}]}))
    text = "\n".join(_call({"name": c["workflow"]}, c, "TS3"))
    assert "NXI" in text and "LEGACY ORDER" not in text and "work_order" not in text
