"""Workflow reports. Each workflow has its own layout (reports/layouts.py); a workflow without one, a failed call and anything
unexpected fall back to the generic report in sage/report.py, so a download never fails because of a layout."""
import json
import logging

from sage.report import build_report
from sage.reports.kit import Report
from sage.reports.layouts import LAYOUTS

log = logging.getLogger("sage.reports")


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
