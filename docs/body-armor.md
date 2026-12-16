# Body armor class

Item templates now have independent `armor_ac` (nullable integer, 0–9999) and
`armor_weight_class` (`light`, `medium`, `heavy`) fields. The existing
`armor_class_part`, `armor_class_min` and `armor_class_max` retain their existing
meaning and values. There are no new dependencies or background processes.

## Coverage and rules

- Equipped Head protects the head.
- Existing Armor templates protect torso and belly by default. New/editable
  templates explicitly select any of the seven body parts with checkboxes.
  Torso and belly now have separate coverage and separate formulas.
- Equipped Shirt protects both arms.
- Equipped Pants and Boots protect both legs. Use the highest effective AC,
  never add these armor pieces together.
- An equipped Shield adds its new `armor_ac` value as a bonus to every part.
  Multiple shields, if present in the equipment grid, use the highest bonus.
- Items in inventory, hands, bags and unrelated equipment slots do not grant AC.
- An item with no new AC value configured grants no armor under this mechanic.
  Existing minN/maxN values are never substituted into the new AC calculation.

Without armor, AC is `8 + DexMod`. Light armor uses `Armor + DexMod`, medium
uses `Armor + min(DexMod, Mastery)`, and heavy uses `Armor`. Negative DEX
modifiers apply to light/medium armor. The shield bonus is then added.
Mastery remains derived from the six base attributes. When armor overlaps,
the piece with the highest result under these standard rules supplies the
`Armor` value and weight-class flags to that part's formula.

## Editable formulas

The existing restricted formula evaluator and CharacterFormula storage are
reused. Formula keys `ac_head`, `ac_torso`, `ac_left_arm`, `ac_right_arm`,
`ac_left_leg`, `ac_right_leg` and `ac_belly` are scoped to a character within a
lobby. On upgrade, an existing shared torso override is copied once to belly.
The two can then be edited independently.

The Health → Formulas panel contains the seven expressions. Site administrators
and that lobby's masters can view and edit them. Players receive only numbers,
including through the API. Default expressions use these numeric variables:

| Variable | Meaning |
| --- | --- |
| Armor | Selected armor's new AC value |
| DexMod | Current dexterity modifier |
| Mastery | Derived character mastery |
| ShieldBonus | Highest equipped shield bonus |
| Unarmored | 1 without configured armor for this part, otherwise 0 |
| LightArmor / MediumArmor / HeavyArmor | 1 for the selected weight class, otherwise 0 |

Empty input restores the default expression. Updates validate and evaluate all
submitted expressions before committing. Invalid expressions preserve saved
formulas and the editing draft. If a saved custom expression later fails after
an equipment/stat change, the standard formula supplies the numeric result;
the management API includes the error, while player responses expose numbers
only. Existing non-AC formulas continue to work independently.

Values are calculated in inventory responses using already-loaded equipment,
and returned immediately when base attributes change. No full page reload is
required when equipment is moved or formulas are saved.

## Validation and deployment

98 Python tests passed against a disposable SQLite database. Tests cover all
weight classes, negative DEX, mastery caps, coverage, overlapping armor, shield
bonuses, formula access, atomic validation, real inventory moves, attribute
updates, template creation/editing, legacy values and idempotent schema updates.
Headless Edge checks passed at widths 320, 375, 390, 768, 1024, 1440 and 1920,
including formula success/error/reset flows, actual item creation through the
UI, player read-only views and site admins holding a player membership.

After review and merge, back up the active SQLite database. In the existing
PythonAnywhere checkout, inspect `git status`, pull with `git pull --ff-only`,
then use Web → Reload. Startup adds the two item columns without deleting data.
Configure the new AC values/types for existing armor and shield templates;
until configured, those items do not grant AC. Updated asset versions refresh
the modified CSS and JavaScript. Production RAM use was not measured.
