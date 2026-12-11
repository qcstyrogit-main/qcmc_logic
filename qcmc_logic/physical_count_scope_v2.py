"""Stock Reconciliation V2 scope model; pure and independent of Frappe.

Rules are a union of selectors, not a Cartesian product. A missing dimension
in a selector means all values in that dimension. Missing movement attribution
is treated conservatively when checking potential intersection.
This module does not acquire locks or authorize database writes.
"""
from dataclasses import dataclass
from enum import Enum


class Mode(str, Enum):
    FULL = "Full Warehouse"
    PARTIAL = "Partial Count"


def _name(value, field, optional=False):
    if value is None and optional:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a nonblank string")
    return value.strip()


@dataclass(frozen=True)
class Selector:
    item: str | None = None
    location: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "item", _name(self.item, "item", True))
        object.__setattr__(self, "location", _name(self.location, "location", True))
        if self.item is None and self.location is None:
            raise ValueError("Partial selector requires item or location")

    def covers(self, item, location):
        return (self.item is None or self.item == item) and (
            self.location is None or self.location == location)

    def intersects(self, other):
        return (self.item is None or other.item is None or self.item == other.item) and (
            self.location is None or other.location is None or self.location == other.location)

    def may_touch(self, item, location):
        return (item is None or self.item is None or self.item == item) and (
            location is None or self.location is None or self.location == location)


@dataclass(frozen=True)
class CountScope:
    warehouse: str
    mode: Mode
    selectors: tuple[Selector, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "warehouse", _name(self.warehouse, "warehouse"))
        object.__setattr__(self, "mode", Mode(self.mode))
        rules = tuple(self.selectors)
        if any(not isinstance(rule, Selector) for rule in rules):
            raise ValueError("Invalid partial scope selector")
        if self.mode is Mode.FULL and rules:
            raise ValueError("Full Warehouse does not accept partial selectors")
        if self.mode is Mode.PARTIAL and not rules:
            raise ValueError("Partial Count requires explicit scope")
        object.__setattr__(self, "selectors", tuple(dict.fromkeys(rules)))

    @classmethod
    def from_payload(cls, warehouse, mode, selectors=()):
        if not isinstance(selectors, (list, tuple)):
            raise ValueError("Selectors must be a list")
        if len(selectors) > 5000:
            raise ValueError("Too many scope selectors")
        rules = []
        for row in selectors:
            if not isinstance(row, dict) or set(row) - {"item", "location"}:
                raise ValueError("Invalid scope selector")
            rules.append(Selector(row.get("item"), row.get("location")))
        return cls(warehouse, mode, tuple(rules))

    def covers(self, warehouse, item, location):
        if self.warehouse != warehouse or not item or not location:
            return False
        return self.mode is Mode.FULL or any(s.covers(item, location) for s in self.selectors)

    def overlaps(self, other):
        if self.warehouse != other.warehouse:
            return False
        if self.mode is Mode.FULL or other.mode is Mode.FULL:
            return True
        return any(a.intersects(b) for a in self.selectors for b in other.selectors)

    def may_touch_movement(self, warehouse, item=None, location=None):
        if warehouse != self.warehouse:
            return False
        return self.mode is Mode.FULL or any(s.may_touch(item, location) for s in self.selectors)

    def missing_counts(self, baseline_keys, counted_keys):
        """An explicit zero counts as reviewed; omission does not."""
        counted = set(counted_keys)
        return sorted((item, location) for item, location in set(baseline_keys)
                      if self.covers(self.warehouse, item, location)
                      and (item, location) not in counted)

    def outside_counts(self, counted_keys):
        return sorted((item, location) for item, location in set(counted_keys)
                      if not self.covers(self.warehouse, item, location))
