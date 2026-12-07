(function (root) {
    'use strict';
    const normalize = difficulty => Math.min(30, Math.max(5, Number(difficulty) || 10));
    const successesCount = successes => Math.max(0, Number(successes) || 0);
    const rules = {
        speed(difficulty, successes) {
            const initial = 1 + (normalize(difficulty) - 5) / 22;
            return initial * (1.1 ** successesCount(successes));
        },
        zone(difficulty, successes, previousLeft = null, random = Math.random) {
            const initial = Math.max(8, Math.min(26, 26 - (normalize(difficulty) - 5) * 0.72));
            const width = initial * (0.75 ** successesCount(successes));
            const available = 100 - width;
            let left = Math.min(1, Math.max(0, random())) * available;
            if (previousLeft !== null && Math.abs(left - previousLeft) < 0.001) {
                left = (left + available / 2) % available;
            }
            return { left, width };
        },
        isHit(position, zone) {
            return position >= zone.left && position <= zone.left + zone.width;
        },
    };
    if (typeof module !== 'undefined' && module.exports) module.exports = rules;
    else root.SkillCheckRules = rules;
})(typeof window !== 'undefined' ? window : globalThis);
