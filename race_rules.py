"""Canonical race choices and automatic, non-stacking racial bonuses."""

RACES = {
    'human': {'name': 'ЛЮДИНА', 'speed': 9, 'capacity': 0},
    'elf': {'name': 'ЕЛЬФ', 'speed': 9, 'capacity': 0},
    'orc': {'name': 'ОРК', 'speed': 9, 'capacity': 0},
    'dwarf': {'name': 'ДВОРФ', 'speed': 7.5, 'capacity': 15},
    'gnome': {'name': 'ГНОМ', 'speed': 7.5, 'capacity': 0},
    'halfling': {'name': 'НАПІВРОСЛИК', 'speed': 7.5, 'capacity': 0},
    'dragonborn': {'name': 'ДРАКОНОРОДЖЕНИЙ', 'speed': 9, 'capacity': 0},
    'tiefling': {'name': 'ТІФЛІНГ', 'speed': 9, 'capacity': 0},
    'beastfolk_land': {'name': 'ЗВІРОЛЮД (НАЗЕМНИЙ)', 'speed': 10.5, 'capacity': 0},
    'beastfolk_air': {'name': 'ЗВІРОЛЮД (ПОВІТРЯНИЙ)', 'speed': 9, 'capacity': 0},
}


def normalize_race(value):
    if not isinstance(value, str):
        return ''
    cleaned = value.strip().casefold()
    for key, race in RACES.items():
        if cleaned in (key, race['name'].casefold()):
            return key
    return ''


def race_bonuses(value):
    # Unknown legacy descriptions remain stored; mechanics stay at the old baseline.
    return RACES.get(normalize_race(value), RACES['human'])
