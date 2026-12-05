"""Step-by-step guide for a health check that did not pass. Built from the last result, never stored."""

_MANY = 10      # values listed inside a step; the table on the setup page has all of them


def _s(title: str, text: str) -> dict[str, str]:
    return {"title": title, "text": text}


def _listed(values: list[str]) -> str:
    more = f"; and {len(values) - _MANY} more in the table on this page" if len(values) > _MANY else ""
    return "; ".join(values[:_MANY]) + more


def _recheck() -> dict[str, str]:
    return _s("Check again", "Back on this page, click Run health check.")


def _role_steps(user: str, values: str) -> list[dict[str, str]]:
    return [
        _s("Find the role of the RFC user", f"SU01 > {user} > Display > Roles tab. Use a role made for Sage, not a shared role."),
        _s("Add the values in PFCG", f"PFCG > the role > Authorizations tab > Change authorization data. Add or maintain: {values}."),
        _s("Generate and compare", f"Generate the profile, then on the User tab run User comparison, so {user} gets the new values."),
    ]


def _coverage(system: dict, message: str, rows: list[dict]) -> list[dict[str, str]]:
    user = system["rfc_user"]
    missing = [f"{r['object']} {r['field']} = {r['value']}" for r in rows if r["object"] and r["status"] == "missing"]
    unsure = [f"{r['object']} {r['field']} = {r['value']}" for r in rows if r["object"] and r["status"] in ("review", "unknown")]
    unfollowed = [r["value"] for r in rows if not r["object"]]
    out = []
    if "inside the function modules are not listed" in message:
        out.append(_s("Make the scan work first", "The list is incomplete until ZFM_AUTH_REQ_LIST runs. Create and activate it "
                      "(see its check on this page and ABAP Objects), then run the health check and read this guide again."))
    if missing:
        out += [
            _s("See what is missing", f"{len(missing)} value(s): {_listed(missing)}."),
            _s("Send one request", "In 'Authorizations for the RFC user', click Copy request for security and paste it into your "
               "ticket for the security team. If you maintain roles yourself, continue with the next steps."),
            *_role_steps(user, "the missing values above"),
        ]
    if unsure:
        out.append(_s("Confirm the values Sage could not verify", f"{_listed(unsure)}. In SUIM > Users > Users by Complex Selection "
                      f"Criteria, enter {user} and the object and value. A value shown as <NAME> is decided at run time: "
                      "ask the security team which values are used."))
    if unfollowed:
        out += [
            _s("Know which calls were not followed", f"{_listed(unfollowed)}. The scan does not read inside these, so any check "
               "they make is not in the table. For standard SAP modules this is expected."),
            _s("Start a trace", f"In SAP GUI run transaction STAUTHTRACE. Enter {user} under 'Trace for user only', then click "
               "Activate Trace. With several application servers, activate it on all of them. Ask Basis if you may not run it."),
            _s("Run the workflow once", "Enable the workflow if it is not enabled (a warning does not block this) and run it from "
               "Sage. Use a test system or sandbox when the workflow changes data."),
            _s("Stop and read the trace", "In STAUTHTRACE click Deactivate Trace, then Evaluate for the time of your run. Show only "
               "failed checks. For a background job also look at the job log in SM37."),
            _s("Act on the result", f"No failed check: nothing to change, and this warning can stay. A failed check: note object, "
               f"field and value, and add them to the role of {user} (PFCG, generate the profile, user comparison). Report the value "
               "so it can be added to the list of this workflow."),
        ]
    if not out:
        out.append(_s("Read the table", "Open 'Authorizations for the RFC user' on this page and look at every value that is not Granted."))
    return [*out, _recheck()]


def fix_steps(kind: str, key: str, name: str, group: str, status: str | None, message: str, system: dict,
              auth_rows: list[dict]) -> list[dict[str, str]]:
    """`name` and `group` are this system's names. Empty when the check passed, never ran or waits on another check."""
    if status not in ("fail", "warn"):
        return []
    user, sid, client = system["rfc_user"], system["sid"], system["client"]
    host, sysnr = system.get("ashost", ""), system.get("sysnr", "")
    if kind == "auth_coverage":
        return _coverage(system, message, auth_rows)
    if kind == "reachable":
        found = [
            _s("Compare the connection data", f"Admin > Systems > {sid}: host {host}, system number {sysnr}. Compare them with the "
               "SAP Logon entry that works."),
            _s("Test the port from the Sage machine", f"In PowerShell there: Test-NetConnection {host} -Port 33{sysnr}"),
            _s("Open the route", "If the port test fails, ask network or Basis for a firewall rule or SAP router route to that port."),
        ]
    elif kind == "login":
        found = [
            _s("Check the user in SAP", f"SU01 > {user} in client {client}: it exists, is not locked, is within its validity dates "
               "and is a System or Dialog user without an initial password."),
            _s("Save the password in Sage again", f"Admin > Systems > {sid}: enter user and password again and save."),
            _s("Read the exact reason", "If it still fails, read 'Last check' on this row, and SM21 on the SAP system."),
        ]
    elif kind == "fm_exists":
        found = [
            _s("Confirm the system", f"In SAP GUI open System > Status on the system where you build the module. It must be {sid}, "
               f"the one Sage connects to (host {host}, system number {sysnr})."),
            _s("Look for the module", f"SE16 > table TFDIR > FUNCNAME = {name}. No row means it is not on this system, or the name differs."),
            _s("Create it if it is missing", f"Click Setup Guide on this row and follow Properties tab by tab in SE37 (function group "
               f"{group or 'of the guide'})."),
            _s("Make it callable", "SE37 > Attributes: select Remote-Enabled Module. Save, then Activate the function group and the module."),
            _s("Use your own name if it differs", "Enter it under 'Object names on this system' on this page and click Save names."),
        ]
    elif kind == "fm_authorized" and message.startswith("cannot verify"):
        found = [
            _s("Check the RFC user name", f"Admin > Systems > {sid} must name an existing SAP user: {user} (SU01, client {client})."),
            _s("Allow the lookup", "The role needs S_RFC with RFC_TYPE = FUNC, RFC_NAME = SUSR_USER_AUTH_FOR_OBJ_GET and ACTVT = 16."),
            *_role_steps(user, "that S_RFC value"),
        ]
    elif kind == "fm_authorized":
        found = _role_steps(user, f"S_RFC with RFC_TYPE = FUNC, RFC_NAME = {name}{f' (or {group})' if group else ''}, ACTVT = 16")
    elif kind == "table_readable":
        found = _role_steps(user, f"S_TABU_NAM with TABLE = {key} and ACTVT = 03 (or S_TABU_DIS for the authorization group of the table)")
    elif kind == "setting":
        found = [
            _s("Fill in the value", f"In 'Settings for this system' on this page, enter {key.replace('_', ' ')}."),
            _s("Save it", "Click Save settings."),
        ]
    elif kind == "ssh_login":
        found = [
            _s("Add SSH access", f"Admin > Systems > {sid}: enter SSH host, user, and a password or private key."),
            _s("Trust the host key", "Test the connection there, compare the fingerprint with the one your Basis or Linux team gives, then trust it."),
        ]
    elif kind == "file_readable":
        found = [
            _s("Check the file on the host", f"Ask whoever administers the host of {sid} to confirm that {name} exists."),
            _s("Give read access", "The SSH user needs read access to the file and enter access to each folder above it, usually "
               "through the group of the SAP administration user."),
        ]
    else:
        return []
    return [*found, _recheck()]
