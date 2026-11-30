# Character and layout updates

Mastery uses the sum of the six stored base attributes (STR, DEX, CON, INT,
WIS, CHA). It is 1 below 54, 2 from 54, 3 from 150, 4 from 294, and 5 from
486. Equipment, conditions, proficiency and derived modifiers do not affect it.
Both old manual mastery update paths reject requests containing `mastery`.
Existing characters recalculate when loaded; no destructive migration is needed.

Debuffs and diseases are descriptive text, not new automatic stat modifiers.
Site admins and the target lobby's masters can save them; players can read them.
Each field accepts at most 5,000 characters. Existing records start empty.

The homepage samples uniformly across enabled abilities in the existing five
class categories (category sort order 1–5, matching the skill initializer).
It performs a count plus one ordered offset query rather than loading all rows
or sorting the dataset randomly. Each authenticated visit samples independently;
repeats are possible. Guests retain the skill browser's authentication boundary.
No ability is granted to a character.

## Validation

- 43 Python tests passed on Python 3.12, Flask 3.1.3,
  Flask-SQLAlchemy 3.1.1 and SQLAlchemy 2.0.46.
- Headless Edge checks at widths 320, 375, 390, 768, 1024, 1440, 1920:
  formula panel starts closed and toggles; notes save hides the editor;
  failed save preserves the editor and draft; cancellation restores saved text;
  no horizontal page overflow; desktop Rules container occupies over 90% width.
- JavaScript syntax check passed. Existing polling tests passed.
- Tested against isolated local SQLite data, not the production database.
- Production memory consumption and a real 512 MB deployment were not measured.

Run backend tests only with a disposable database directory: the existing test
fixtures recreate tables. For example, from the repository on a development machine:

```bash
DRA_DATA_DIR=/tmp/dra-test-character-updates python -m pytest tests -q
node --check static/inventory.js
node --test tests/test_polling.cjs
```

## PythonAnywhere deployment after approval and merge

1. Back up the active SQLite database using SQLite's backup facility before the
   update. Use the database path configured by the running app (`DRA_DATA_DIR`,
   or the app's default `instance/databaseDRA.db`). Preserve user uploads.
2. In `~/DRAsite`, inspect `git status`, then run `git pull --ff-only` after the
   PR is merged into main. If local changes block the update, review them;
   do not use `git reset --hard` to discard server changes.
3. No new dependencies were added. Keep the Web app's existing virtualenv.
4. Reload the app in PythonAnywhere's Web tab. The existing startup schema
   updater adds `debuffs` and `diseases` text columns if missing; existing rows
   and other columns are preserved. The update is idempotent.
5. Check the error log and verify the health tab, admin/master edits, notes,
   homepage card and Rules layout. CSS/JS version parameters were updated so
   browsers request the new assets.

The News route is retired and returns the standard 404. Notes now save on
explicit confirmation, supporting cancellation without persisting the draft.
