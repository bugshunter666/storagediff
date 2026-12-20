"""Read and compare solc storage layouts.

The layout comes from the compiler, not from reading Solidity source: solc's
`storageLayout` output is what actually decides where a variable lives, and a
regex over the source cannot see inheritance order, packing or the gaps an
upgradeable contract leaves behind.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional


class LayoutError(Exception):
    """The file is not a usable storage layout."""


@dataclass
class Slot:
    label: str
    slot: int
    offset: int
    type: str
    number_of_bytes: Optional[int] = None


@dataclass
class Layout:
    contract: str
    slots: List[Slot] = field(default_factory=list)


def load(path: str, contract: Optional[str] = None) -> Layout:
    """Load a layout from a solc artifact, a combined-json file or a Foundry artifact."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except OSError as exc:
        raise LayoutError(f"cannot read {path}: {exc}") from exc
    except ValueError as exc:
        raise LayoutError(f"{path} is not JSON: {exc}") from exc

    # Foundry: out/X.sol/X.json -> {"storageLayout": {...}, "contractName": ...}
    if isinstance(data, dict) and "storageLayout" in data:
        name = data.get("contractName") or contract or path
        return _parse(data["storageLayout"], name)

    # solc --combined-json storage-layout: {"contracts": {"a.sol:X": {"storageLayout": ...}}}
    if isinstance(data, dict) and "contracts" in data:
        contracts = data["contracts"]
        if contract:
            key = next((k for k in contracts if k.endswith(":" + contract)), None)
            if key is None:
                raise LayoutError(f"contract {contract} not found; have: {', '.join(sorted(contracts))}")
            return _parse(contracts[key]["storageLayout"], key)
        if len(contracts) == 1:
            key = next(iter(contracts))
            return _parse(contracts[key]["storageLayout"], key)
        raise LayoutError("several contracts in this file; pass --contract")

    # Bare storageLayout object
    if isinstance(data, dict) and "storage" in data:
        return _parse(data, contract or path)

    raise LayoutError(f"{path} has no storageLayout")


def _parse(layout: dict, name: str) -> Layout:
    if not isinstance(layout, dict) or "storage" not in layout:
        raise LayoutError(f"{name}: storageLayout has no 'storage' array")
    slots: List[Slot] = []
    for entry in layout["storage"]:
        try:
            slots.append(Slot(
                label=entry["label"],
                slot=_int(entry["slot"]),
                offset=int(entry["offset"]),
                type=entry["type"],
                number_of_bytes=_bytes_for(layout, entry["type"]),
            ))
        except (KeyError, TypeError, ValueError) as exc:
            raise LayoutError(f"{name}: malformed storage entry {entry!r} ({exc})") from exc
    return Layout(contract=name, slots=slots)


def _int(value) -> int:
    """solc writes slots as decimal strings ("0", "10"), never hex."""
    if isinstance(value, str):
        text = value.strip().lower()
        if text.startswith("0x"):
            return int(text, 16)
        return int(text, 10)
    return int(value)


def _bytes_for(layout: dict, type_id: str) -> Optional[int]:
    types = layout.get("types") or {}
    info = types.get(type_id) or {}
    value = info.get("numberOfBytes")
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return None
    return value if isinstance(value, int) else None
