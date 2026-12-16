"""Body armor inputs, independent of the legacy minN/maxN item mechanic."""

BODY_PARTS = {
    'head': 'Голова', 'torso': 'Торс', 'belly': 'Живіт',
    'left_arm': 'Ліва рука', 'right_arm': 'Права рука',
    'left_leg': 'Ліва нога', 'right_leg': 'Права нога',
}
SLOT_COVERAGE = {
    'equip_head': ('head',), 'equip_armor': ('torso', 'belly'),
    'equip_shirt': ('left_arm', 'right_arm'),
    'equip_pants': ('left_leg', 'right_leg'),
    'equip_boots': ('left_leg', 'right_leg'),
}
ARMOR_CLASSES = {'light', 'medium', 'heavy'}
LEGACY_ARMOR_FORMULA = (
    'Unarmored * (10 + DexMod) + (1 - Unarmored) * '
    '(Armor + LightArmor * DexMod + MediumArmor * min(DexMod, Mastery)) + ShieldBonus'
)
DEFAULT_ARMOR_FORMULA = LEGACY_ARMOR_FORMULA.replace('10 + DexMod', '8 + DexMod')
ARMOR_VARIABLES = {'Armor', 'DexMod', 'Mastery', 'ShieldBonus', 'Unarmored',
                   'LightArmor', 'MediumArmor', 'HeavyArmor'}


def body_armor_contexts(instances, dex_modifier, mastery):
    """Choose the highest effective armor per part; shields never stack."""
    candidates = {part: [] for part in BODY_PARTS}
    shield = 0
    for instance in instances:
        definition = instance.definition
        if definition is None or definition.armor_ac is None:
            continue
        base = definition.armor_ac
        if instance.container_i == 'equip_shield':
            shield = max(shield, base)
            continue
        if instance.container_i not in SLOT_COVERAGE:
            continue
        coverage = definition_coverage(definition, instance.container_i)
        weight_class = definition.armor_weight_class or 'light'
        if weight_class not in ARMOR_CLASSES:
            continue
        bonus = dex_modifier if weight_class == 'light' else min(dex_modifier, mastery) if weight_class == 'medium' else 0
        for part in coverage:
            candidates[part].append((base + bonus, base, weight_class))
    contexts = {}
    for part, choices in candidates.items():
        selected = max(choices) if choices else None
        contexts[part] = {
            'Armor': selected[1] if selected else 0,
            'DexMod': dex_modifier, 'Mastery': mastery, 'ShieldBonus': shield,
            'Unarmored': int(selected is None),
            'LightArmor': int(selected is not None and selected[2] == 'light'),
            'MediumArmor': int(selected is not None and selected[2] == 'medium'),
            'HeavyArmor': int(selected is not None and selected[2] == 'heavy'),
        }
    return contexts


def definition_coverage(definition, slot=None):
    """None retains legacy coverage; an explicit empty list means no protection."""
    import json
    raw = getattr(definition, 'armor_coverage', None)
    if raw is None:
        return list(SLOT_COVERAGE.get(slot, ())) if slot else None
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        return []
    return [part for part in parsed if isinstance(part, str) and part in BODY_PARTS] if isinstance(parsed, list) else []
