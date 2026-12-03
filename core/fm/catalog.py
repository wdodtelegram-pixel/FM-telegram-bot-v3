"""
Facility-management trade catalog and status vocabulary.

This is the single source of truth for the maintenance side of the platform.
It drives, all at once:

  * which /commands the Telegram bot exposes  (bot/handlers/browse.py)
  * the category filter the REST API validates (routes/maintenance.py)
  * the dropdowns the React app renders       (GET /api/maintenance/categories)
  * the column the workbook importer matches  (scripts/import_workbook.py)

TO ADD A SIXTH TRADE: add one entry to CATEGORIES. Nothing else needs to
change -- no migration, no new handler, no frontend edit. That property is
why MaintenanceJob.category is a plain string validated against this dict
rather than a database enum.

Lifted from the FM chatbot's config.py, which had the same design.
"""

# key    -> the Telegram command, i.e. /acmv, and the API's category filter
# name   -> human-readable heading used in message titles and the web UI
# excel  -> the exact string written in a workbook's "Category" column
# blurb  -> short description shown in the bot's /start menu
# emoji  -> visual marker that keeps long chat messages scannable
CATEGORIES = {
    "acmv": {
        "name": "ACMV",
        "excel": "ACMV",
        "blurb": "ACMV servicing",
        "emoji": "❄️",
    },
    "lift": {
        "name": "Lift & Escalator",
        "excel": "Lift & Escalator",
        "blurb": "Lift and escalator servicing",
        "emoji": "🛗",
    },
    "landscaping": {
        "name": "Landscaping",
        "excel": "Landscaping",
        "blurb": "Landscaping maintenance by zone (1-4)",
        "emoji": "🌳",
    },
}

# The canonical category strings, i.e. what actually goes in the database.
CATEGORY_NAMES = [meta["name"] for meta in CATEGORIES.values()]

# Reverse lookup: canonical name -> command key. Used when rendering a stored
# job back into a bot message or a UI badge.
KEY_BY_NAME = {meta["name"]: key for key, meta in CATEGORIES.items()}


def replace_categories(mapping):
    """
    Swap the live category list for `mapping` ({key: {name, blurb, emoji, ...}}).

    Equipment types are editable in the database, so the process refreshes this
    from there (core/equipment.py). The dict and list objects are updated IN
    PLACE: every module that did `catalog.CATEGORIES.items()` sees the change
    with no re-import. An empty mapping is ignored so a database with no types
    keeps the built-in defaults rather than losing every trade.
    """
    if not mapping:
        return
    CATEGORIES.clear()
    for key, meta in mapping.items():
        CATEGORIES[key] = {"excel": meta["name"], **meta}
    CATEGORY_NAMES[:] = [meta["name"] for meta in CATEGORIES.values()]
    KEY_BY_NAME.clear()
    KEY_BY_NAME.update({meta["name"]: key for key, meta in CATEGORIES.items()})


def category_key(name):
    """Command key for a stored category name, or None if it is not a known trade."""
    return KEY_BY_NAME.get((name or "").strip())


def category_name(key):
    """Canonical category name for a command key, or None."""
    meta = CATEGORIES.get((key or "").strip().lower())
    return meta["name"] if meta else None


def resolve_category(value):
    """
    Accept either a command key ("acmv") or a canonical name ("ACMV") and
    return the canonical name. Returns None when the value is not a known
    trade, which is how the API turns a bad ?category= into a 400.

    Matching is case-insensitive because staff type category names by hand
    into spreadsheets and are not consistent about it.
    """
    text = (value or "").strip()
    if not text:
        return None

    meta = CATEGORIES.get(text.lower())
    if meta:
        return meta["name"]

    lowered = text.lower()
    for name in CATEGORY_NAMES:
        if name.lower() == lowered:
            return name
    return None


# ---------------------------------------------------------------------------
# Frequency (how often a preventive item recurs) and Landscaping zones
# ---------------------------------------------------------------------------
FREQUENCIES = ["Weekly", "Fortnightly", "Monthly", "Quarterly", "Half-yearly", "Yearly"]

# Days between occurrences, used to work out the next date.
FREQUENCY_DAYS = {"Weekly": 7, "Fortnightly": 14, "Monthly": 30, "Quarterly": 91,
                  "Half-yearly": 182, "Yearly": 365}

_FREQUENCY_CANONICAL = {
    "weekly": "Weekly", "week": "Weekly", "every week": "Weekly", "1w": "Weekly",
    "fortnightly": "Fortnightly", "fortnight": "Fortnightly", "biweekly": "Fortnightly",
    "bi-weekly": "Fortnightly", "every 2 weeks": "Fortnightly", "2w": "Fortnightly",
    "monthly": "Monthly", "month": "Monthly", "every month": "Monthly", "1m": "Monthly",
    "quarterly": "Quarterly", "quarter": "Quarterly", "every 3 months": "Quarterly", "3m": "Quarterly",
    "half-yearly": "Half-yearly", "half yearly": "Half-yearly", "halfyearly": "Half-yearly",
    "biannual": "Half-yearly", "semi-annual": "Half-yearly", "semiannual": "Half-yearly",
    "every 6 months": "Half-yearly", "6m": "Half-yearly",
    "yearly": "Yearly", "annual": "Yearly", "annually": "Yearly", "every year": "Yearly", "1y": "Yearly",
}

# Landscaping is organised in four zones (a zonal map defines them).
ZONES = (1, 2, 3, 4)
ZONE_CATEGORY_KEY = "landscaping"


def canonical_frequency(value, default=None):
    """Normalise a frequency written by a human. Unknown text gives `default` (None)."""
    return _FREQUENCY_CANONICAL.get((value or "").strip().lower(), default)


def parse_zone(value):
    """1-4 from 'Zone 2', '2', 'Z2'; None for blank. Raises ValueError for anything else."""
    text = (str(value) if value is not None else "").strip().lower()
    if not text:
        return None
    digits = text.replace("zone", "").replace("z", "").strip()
    if digits.isdigit() and int(digits) in ZONES:
        return int(digits)
    raise ValueError(f'unknown zone "{value}" (use 1, 2, 3 or 4)')
