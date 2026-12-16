# Movement and KI formula update

- Movement speed: `racial base speed + 1.5 * DEX modifier` (9 m for a human), with speed zero when the
  modifier is -3 or lower. Half-point speeds are preserved.
- Maximum KI: `(derived mastery + sqrt(base WIS)) * class KI multiplier`.
  Integer KI retains the existing rounding-down rule. A zero class multiplier
  now gives zero maximum KI, consistent with the formula. Current KI is not
  reset by this update.
- Mana and Reason are removed from the Formulas editor and its API allowlist.
  Existing stored formulas for these fields remain in the database but are no
  longer evaluated. The underlying stats, health controls and formula variables
  remain available; no data is deleted.

Validation: 75 Python tests passed, including all speed cases, all existing
class multipliers, base WIS versus modifiers, read-only mastery, permissions,
and retired formula API fields. Headless Edge checks passed at widths 320,
375, 390, 768, 1024, 1440 and 1920. JavaScript syntax and diff checks passed.
Tests used a disposable local SQLite database; production RAM was not measured.

Deployment after review and merge: in the existing PythonAnywhere checkout,
run `git status`, then `git pull --ff-only`, then Web → Reload. Review any local
changes that block pulling rather than discarding them. No new dependencies or
schema changes are needed. The inventory script version was bumped for caches.
