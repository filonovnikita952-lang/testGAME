# Hands-only base storage and progressive Skill Check

## Inventory

The retired `inv_main` grid is removed from the lobby, inventory payload,
placement allowlist and shop destinations. Hands retains the same markup,
5×3 dimensions, location in the equipment panel, drag/split/rotate actions and
manual placement rules. Storage controls and the global weight display remain
available without an empty base grid.

Automatic placement order is equipped bags, belt quick storage, compatible
equipment/special slots, then Hands. This order is used for template issuance,
GiveID, transfers, player drops to the master and invalid-placement recovery.
Manual placement in Hands is still allowed regardless of available bag space.
No-space issuance/transfer fails rather than inventing another hidden grid.
Template edits that cannot fit existing items roll back instead of hiding them
in the retired inventory.

### Authorized deletion on deployment

At startup the idempotent cleanup deletes **all item instances in `inv_main`**,
as requested. It also removes their owned bag/belt contents recursively so they
cannot leave inaccessible orphan items. Item templates, items already in Hands,
equipped items and contents of surviving equipped bags are retained. Cleanup
is processed in batches of 200 base items and logs only the number deleted.

## Skill Check

The initial speed and zone width retain their difficulty-based values.
After `n` confirmed successes:

- speed = initial speed × `1.1 ** n`;
- safe-zone width = initial width × `0.75 ** n`;
- the zone moves to a new random position fully inside the track.

Misses and status polling do not resize or relocate the zone. Hit detection
checks both edges of the relocated zone. An in-flight guard prevents duplicate
attempt requests, and delayed status responses cannot undo confirmed progress.
A new check resets progression. Existing required successes, permitted failures,
cooldown, cancellation and 30-second server time limit remain unchanged. UTC
deadline strings are interpreted as UTC in the timer so local browser timezones
do not incorrectly show zero time immediately.

## Validation

- 106 Python tests passed using a disposable database, including cleanup scope,
  idempotence, no-space rollback, bag/equipment priorities, full and partial
  transfers, player drops and unchanged armor behavior.
- Six Node tests passed, covering polling and Skill Check progression, moved
  zone boundaries, controller polling stability and resets.
- Headless Edge checks at widths 320, 390, 768 and 1440 verified no base grid,
  Hands manual movement and unchanged grid dimensions after updates. The actual
  Skill Check UI and API confirmed three successive hits, the exact speed/width
  factors, new positions, unchanged zone after polling/misses and a working timer
  in the Europe/Kyiv timezone.
- JavaScript syntax and diff checks passed. Production RAM was not measured.

## Deploy after review and merge

Pull the merged main branch in the PythonAnywhere checkout and use Web → Reload.
No new dependencies or schema columns are needed. **The first reload performs
the authorized permanent deletion described above.** Asset version parameters
request the updated inventory and Skill Check scripts.
