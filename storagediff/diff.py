"""Compare two storage layouts and classify what changed."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from .layout import Layout, Slot


@dataclass
class Change:
    kind: str          # added | removed | moved | resized | retyped | renamed
    label: str
    detail: str
    breaking: bool

    def describe(self) -> str:
        mark = "BREAKING" if self.breaking else "ok"
        return f"{mark:8s} {self.kind:8s} {self.label}: {self.detail}"


def _key(slot: Slot) -> tuple:
    return (slot.slot, slot.offset)


def compare(old: Layout, new: Layout) -> List[Change]:
    """Every difference that matters for an upgrade.

    Breaking means: a variable that existed before is now at a different
    location, has a different type or size, or is gone. Added variables are not
    breaking on their own, but an added variable that lands on a slot an older
    variable still uses is a collision and is reported as breaking.
    """
    changes: List[Change] = []
    old_by_label = {s.label: s for s in old.slots}
    new_by_label = {s.label: s for s in new.slots}
    new_by_slot = {_key(s): s for s in new.slots}

    for label, old_slot in old_by_label.items():
        new_slot = new_by_label.get(label)
        if new_slot is None:
            occupant = new_by_slot.get(_key(old_slot))
            where = f"slot {old_slot.slot} offset {old_slot.offset}"
            if occupant is not None and occupant.label != label:
                changes.append(Change(
                    "removed", label,
                    f"gone, and {occupant.label!r} now occupies {where}",
                    breaking=True,
                ))
            else:
                changes.append(Change("removed", label, f"gone from {where}", breaking=True))
            continue

        if (old_slot.slot, old_slot.offset) != (new_slot.slot, new_slot.offset):
            changes.append(Change(
                "moved", label,
                f"slot {old_slot.slot} offset {old_slot.offset} -> "
                f"slot {new_slot.slot} offset {new_slot.offset}",
                breaking=True,
            ))
        if old_slot.type != new_slot.type:
            changes.append(Change(
                "retyped", label, f"{old_slot.type} -> {new_slot.type}", breaking=True,
            ))
        elif (old_slot.number_of_bytes is not None and new_slot.number_of_bytes is not None
              and old_slot.number_of_bytes != new_slot.number_of_bytes):
            changes.append(Change(
                "resized", label,
                f"{old_slot.number_of_bytes} -> {new_slot.number_of_bytes} bytes",
                breaking=True,
            ))

    for label, new_slot in new_by_label.items():
        if label in old_by_label:
            continue
        occupant = next((s for s in old.slots if _key(s) == _key(new_slot)), None)
        if occupant is not None:
            changes.append(Change(
                "added", label,
                f"lands on slot {new_slot.slot} offset {new_slot.offset}, "
                f"which {occupant.label!r} still uses",
                breaking=True,
            ))
        else:
            changes.append(Change(
                "added", label,
                f"slot {new_slot.slot} offset {new_slot.offset} ({new_slot.type})",
                breaking=False,
            ))

    changes.sort(key=lambda c: (not c.breaking, c.kind, c.label))
    return changes


def summary(changes: List[Change]) -> tuple:
    breaking = sum(1 for c in changes if c.breaking)
    return len(changes), breaking
