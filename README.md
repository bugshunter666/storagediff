# storagediff

[![ci](https://github.com/bugshunter666/storagediff/actions/workflows/test.yml/badge.svg)](https://github.com/bugshunter666/storagediff/actions/workflows/test.yml)

Compare the storage layout of two compiled Solidity contracts and flag the changes that corrupt an upgrade.

```
pipx install git+https://github.com/bugshunter666/storagediff
```

Solidity lays variables out at compile time. Insert one variable above an existing one, reorder inheritance, or narrow a type, and every variable below it moves. On a proxy that is not a compile error: the new implementation reads its neighbour's slot and writes over it. The compiler cannot warn you, because each build is internally consistent.

`storagediff` takes the layouts solc itself emits, compares them, and exits non-zero when a variable that existed before is gone, moved, retyped, resized, or shadowed by a new one.

## What it compares

Two `storageLayout` files from the compiler:

```sh
# per contract, from a Foundry project
forge inspect src/Vault.sol:Vault storage-layout --json > v1.json

# or from solc directly
solc --storage-layout --combined-json storage-layout src/Vault.sol > combined.json

storagediff v1.json v2.json
```

It reads Foundry artifacts (`{"storageLayout": ...}`), `solc --combined-json` output, and a bare layout object, so all three routes work without conversion.

## A real run

A `Vault` with `owner`/`paused` inherited, then `totalAssets`, then `balances`. The second build adds `feeBps` *above* `totalAssets`:

```
$ storagediff v1.json v2.json
storagediff 0.1.0
  old: v1.json (4 variables)
  new: v2.json (5 variables)

CHANGES
  BREAKING added    feeBps: lands on slot 1 offset 0, which 'totalAssets' still uses
  BREAKING moved    balances: slot 2 offset 0 -> slot 3 offset 0
  BREAKING moved    totalAssets: slot 1 offset 0 -> slot 2 offset 0

SUMMARY
  3 change(s), 3 breaking
  an upgrade applied on top of these layouts can corrupt storage
```

The same variable appended at the end instead:

```
$ storagediff v1.json v3.json
storagediff 0.1.0
  old: v1.json (4 variables)
  new: v3.json (5 variables)

CHANGES
  ok       added    feeBps: slot 3 offset 0 (t_uint256)

SUMMARY
  1 change(s), 0 breaking
```

Both runs exit `1`: the layouts differ. Append-only is safe, and the output says so without hiding it. Identical layouts exit `0`.

`--json` prints the same facts for a pipeline:

```json
{
  "tool": "storagediff",
  "version": "0.1.0",
  "old": {"contract": "v1.json", "variables": 4},
  "new": {"contract": "v2.json", "variables": 5},
  "changes": [
    {"kind": "added", "label": "feeBps", "detail": "lands on slot 1 offset 0, which 'totalAssets' still uses", "breaking": true},
    {"kind": "moved", "label": "balances", "detail": "slot 2 offset 0 -> slot 3 offset 0", "breaking": true}
  ],
  "total": 3,
  "breaking": 3
}
```

## Exit codes

| code | meaning |
| --- | --- |
| 0 | layouts are identical |
| 1 | layouts differ (read `breaking` to know whether an upgrade is unsafe) |
| 2 | usage error, unreadable file, or a file with no usable storage layout |

Every code above was produced by running the command, not copied from a plan. `2` is both the usage code and the load-failure code on purpose: argparse already reserves `2` for bad arguments, and giving a second meaning to a different number would make a broken invocation look like a successful comparison.

## What "breaking" means here

A change is breaking when a variable that existed in the old layout:

- is **gone** (and something else may now own its slot),
- **moved** to a different slot or offset,
- **retyped**, or **resized** within the same type family,
- is **shadowed** by a newly added variable that lands on its slot and offset.

An added variable on a free slot is not breaking on its own. Neither is a rename: the label is not what the EVM reads, so a rename keeps the layout intact and is reported only through its neighbours' movement.

## Limits

- It compares **what solc emitted**. If you compiled with the wrong settings, ran a different solc version than production, or did not rebuild the old contract, the comparison is between two files, not between two deployed contracts.
- It does **not** read a deployed contract's storage. It cannot tell you which layout is actually live behind a proxy; it tells you whether the layout you are about to deploy matches the one you had.
- Struct and fixed-array members are compared at the level solc exposes them in `storageLayout`, not member by member inside a struct that did not change its own slot.
- **Same type, different meaning** is invisible: turning `uint256 totalAssets` into `uint256 totalLiabilities` in place keeps the layout and this tool will not object.
- It says nothing about storage gaps in upgradeable contracts. A shrinking `__gap` next to appended variables keeps the total size the same and still moves everything after it, which shows up as movement, not as a gap problem.
- It does not detect uninitialised storage in a new implementation, unsafe delegatecall targets, or anything about the proxy pattern itself.

This is a layout differ, not an upgrade auditor. It answers one question well: does the new build put a variable where the old build did not.

## Tests

25 tests, no network, no compiler needed at test time: real solc-shaped fixtures cover packing, reordering, retyping, resizing, slot collisions, removal, all three input formats, and the three exit codes.

```sh
python3 -m unittest discover -s tests
```

## License

MIT.
