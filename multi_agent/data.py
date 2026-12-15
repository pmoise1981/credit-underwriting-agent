# Loads the synthetic applicant data file.
# It is read fresh on every call, so an edit to the JSON (e.g. a repeat borrower
# coming back with new numbers) is seen by the very next tool call.
import json

from . import settings


def load_data() -> dict:
    """Return {"applicants": {...}, "credit_reports": {...}}, each keyed by applicant ID."""
    with open(settings.DATA_FILE) as f:
        return json.load(f)
