"""Workflow reports. Each workflow has its own layout (reports/layouts.py); a workflow without one, a failed call and anything
unexpected fall back to the generic report in sage/report.py, so a download never fails because of a layout."""
import json
import logging

from sage.report import build_report
from sage.reports.kit import Report
from sage.reports.layouts import LAYOUTS

log = logging.getLogger("sage.reports")


def report_output(workflow: str, output: str | None) -> str | None:
    """Omit retired fields even when a report has to display the stored result directly."""
    if workflow != "sap_addon_uninstall_guide" or not output or '"work_order"' not in output:
        return output
    try:
        data = json.loads(output)
    except ValueError:
        return output
    if isinstance(data, dict) and isinstance(data.get("components"), list):
        for component in data["components"]:
            if isinstance(component, dict):
                component.pop("work_order", None)
        return json.dumps(data, ensure_ascii=False)
    return output


def _laid_out(workflow: str, meta: dict, call_input: dict, output: str | None) -> Report | None:
    layout = LAYOUTS.get(workflow)
    if not (layout and output and meta.get("status") == "ok"):
        return None
    data = json.loads(output)
    if not isinstance(data, dict):
        return None
    rep = Report(layout[0], meta, call_input, data)
    layout[1](rep)
    return rep


def build(workflow: str, meta: dict, call_input: dict, output: str | None) -> bytes:
    output = report_output(workflow, output)
    try:
        rep = _laid_out(workflow, meta, call_input, output)
        if rep:
            return rep.finish()
    except Exception:  # noqa: BLE001 - the generic report still answers the user
        log.exception("report layout of %s failed", workflow)
    return build_report(meta, call_input, output)


def view(workflow: str, meta: dict, call_input: dict, output: str | None) -> dict:
    """The facts and tables of a finished call for the chat. Empty when there is no layout: the raw result is still shown."""
    try:
        rep = _laid_out(workflow, meta, call_input, output)
        if rep:
            return rep.view()
    except Exception:  # noqa: BLE001 - the chat still shows the raw result
        log.exception("report view of %s failed", workflow)
    return {"facts": [], "notes": [], "tables": [], "texts": []}
