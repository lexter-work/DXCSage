import json

from sage.chat_export import replaced_calls, work_orders


def call(i, comps, classified=False, status="ok"):
    data = {"components": comps, **({"classifications": [{"component": comps[0]}]} if classified else {})}
    return {"id": i, "workflow": "sap_addon_uninstall_guide", "system_id": 1, "status": status, "input": json.dumps(data)}


def test_only_an_unclassified_call_that_was_run_again_with_a_classification_is_replaced():
    calls = [call(1, ["a", "B"]), call(2, ["C"]), call(3, ["B", "A"], True), call(4, ["C"], True, "error"), call(5, ["B", "A"])]
    assert replaced_calls(calls) == {1}


def test_work_orders_keep_one_block_per_component_and_the_steps_once():
    order = lambda c, level: f"Component: {c}\nImpact: {level}\n\n{'-' * 70}\nBASIS ACTIONS\nPlan the removal of {c} in TS3.\n"
    text = "\n".join(work_orders({"NXI": order("NXI", "HIGH"), "UIDP": order("UIDP", "LOW")}))
    assert text.count("Plan the removal of <component> in TS3.") == 1 and text.count("BASIS ACTIONS") == 1
    assert "Component: NXI\nImpact: HIGH" in text and "Component: UIDP" in text
