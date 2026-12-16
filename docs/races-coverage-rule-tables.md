# Races, armor coverage and rule tables

## Character mechanics

Unarmored body AC is now `8 + DexMod`. Medium armor remains
`Armor + min(DexMod, Mastery)` (Mastery is the current derived БМ).
Existing explicitly saved standard formulas using the old base of 10 resolve
to the new standard. Intentional custom expressions remain editable overrides.

Armor templates expose seven independent coverage checkboxes during creation
and editing. Only selected parts receive protection from an equipped piece;
overlapping pieces use the highest effective AC. Shield bonuses still apply to
all parts. Old templates without explicit coverage retain their slot-based
coverage until edited. Explicitly selecting no parts means no body protection.
Legacy minN/maxN fields are unaffected.

The race dropdown replaces free-text race editing. Human, elf, orc, dragonborn,
tiefling and aerial beastfolk have base speed 9 m; dwarf, gnome and halfling
7.5 m; land beastfolk 10.5 m. Add 1.5 m per DEX modifier, retaining zero speed
at modifiers -3 or lower. No flight mechanic is implied by aerial beastfolk.
API writes accept only the ten canonical choices (or exact display-name aliases).
Known legacy names map to the dropdown; unknown descriptions remain stored
and use the previous 9 m baseline until a choice is made.

Dwarves add exactly 15 kg to the **maximum** carrying load, not to the comfort
threshold that the existing overload UI multiplies by three. Weight payloads
now include `maximum`; repeated selections do not stack bonuses. Changing
race immediately updates speed and maximum weight without reloading the page.
The existing self/master/admin edit permissions are retained.

## Rule tables

The rule creation and editing forms have a table builder with editable cells,
headers, 1–30 data rows and 1–10 columns. Administrators can insert multiple
tables alongside text, select an existing table and update its cells/size.
Apply the table to the card body, then save the card normally. Tables are
stored as escaped Markdown in the existing body field, preserving search,
links, inline formatting and the current 9999-character body limit.

Players see read-only semantic HTML tables. Cell content passes through the
existing safe inline formatter; raw HTML is escaped. Wide tables scroll within
their container on phones. No new dependencies or table database are required.

## Upgrade and validation

Startup adds nullable `item_definition.armor_coverage`. In that migration,
existing `ac_torso` overrides are copied to `ac_belly` once, preserving the old
shared values before allowing independent edits. Existing item templates and
character records are retained. No changes to mail settings are involved.

160 Python tests passed, covering races, all speed modifiers, maximum weight,
non-stacking bonuses, permissions, coverage validation/updates, legacy defaults
and idempotent migration. Nine Node tests passed, including table round-trips,
mixed text/multiple tables and HTML escaping. Headless Edge verified actual
race selection and persistence, dwarf weight changes, armor creation/coverage,
table creation/editing/reload and player read-only rendering. Mobile/desktop
screenshots were inspected at 390 and 1440 px. Production RAM was not measured.

After review and merge, back up the active SQLite database, pull main in the
existing PythonAnywhere checkout and use Web → Reload. No dependency install
is needed. Updated asset versions request the new scripts and styles.
