"""Reads and writes the pantry file: a JSON object of {name: {qty, unit, expires}}."""
import datetime
import json
import os


def default_path():
    return os.environ.get("PANTRY_FILE") or os.path.join(os.path.expanduser("~"), ".pantry.json")


def today():
    """Today's date; PANTRY_TODAY (YYYY-MM-DD) overrides it."""
    override = os.environ.get("PANTRY_TODAY")
    if override:
        return datetime.date.fromisoformat(override)
    return datetime.date.today()


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save(path, items):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, sort_keys=True)
    os.replace(tmp, path)


def add(items, name, qty, unit=None, expires=None):
    """Add qty of an item. An existing item keeps its unit and date unless new ones are given."""
    item = items.get(name, {"qty": 0.0, "unit": None, "expires": None})
    item["qty"] = item["qty"] + qty
    if unit:
        item["unit"] = unit
    if expires:
        item["expires"] = expires
    items[name] = item
    return item
