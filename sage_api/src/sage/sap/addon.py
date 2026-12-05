"""Component names, eligibility evidence, and risk for add-on uninstall analysis."""
import re

COMPONENT_RE = re.compile(r"^[A-Z][A-Z0-9_/-]{0,29}$")
PATCH_TYPES = ("AOI", "AOX", "AOS", "AOU", "CVD")     # install, upgrade, supplement, update, CVD: not a deinstall package
PACKAGE_RE = re.compile(r"^[A-Z0-9_/$]{1,30}$")
HASH_NAMED = ("LRCC", "ADVC", "CCAC")     # their TADIR names are generated hashes: a leading Z or Y is chance
CATEGORIES = {"sap_core": "Part of the SAP core or a technical base", "industry_solution": "SAP industry or line-of-business solution",
              "sap_optional": "Optional SAP add-on", "partner_or_customer": "Partner or customer add-on", "unknown": "Could not be told"}


def normalize(component: str) -> str:
    c = component.strip().upper() if isinstance(component, str) else ""
    if not COMPONENT_RE.fullmatch(c):
        raise ValueError(f"Invalid component name '{component}'. Use 1-30 characters: a leading letter, then letters, digits, - _ /.")
    return c


def current_patch(rows: list[dict], release: str) -> str:
    """The component's current patch as SAINT reads it: newest install or update row of this release, by (TO_REL, PATCH)."""
    cand = [r for r in rows if r["COMP_REL"].strip() == release]
    cand.sort(key=lambda r: (r["TO_REL"].strip(), r["PATCH"].strip()), reverse=True)
    return cand[0]["PATCH"].strip() if cand else ""


def is_custom(object_type: str, name: str, source_system: str) -> bool:
    """A Z or Y name is custom only when SAP did not deliver the object (TADIR SRCSYSTEM) and the name is not a hash."""
    return object_type not in HASH_NAMED and source_system.upper() != "SAP" and name.upper().startswith(("Z", "Y"))


def risk(custom_objects: int, category: str = "", objects: int = 1, partial: bool = False, impact: str = "no_effect_found",
         high: tuple[str, ...] = (), medium: tuple[str, ...] = ()) -> tuple[str, list[str]]:
    """The level from facts: the custom (Z*) objects in the component's packages and what the impact checks found (`high` and
    `medium` describe the findings of each weight; `impact` is their verdict). Without a finding, an incomplete look is unknown,
    not low. The category the model gave is a judgment: it can only raise the level."""
    unsure = partial or not objects or impact == "incomplete"
    level = "HIGH" if high or custom_objects > 50 else "MEDIUM" if medium or custom_objects > 10 else "UNKNOWN" if unsure else "LOW"
    factors = ([f"{custom_objects} custom object(s) sit in the packages of this component"] if custom_objects
               else [f"No custom objects found in the {'objects that were read' if partial else 'packages of this component'}"] if objects
               else ["No repository object was found, so the impact is unknown"])
    factors += [*high, *medium]
    if impact == "incomplete":
        factors.append("The impact checks could not look at everything")
    if category == "sap_core":
        level = "HIGH"
        factors.append("Classified as part of the SAP core or a technical base (AI judgment)")
    elif category == "industry_solution" and level in ("LOW", "UNKNOWN"):
        level = "MEDIUM"
        factors.append("Classified as an SAP industry or line-of-business solution (AI judgment)")
    return level, factors
