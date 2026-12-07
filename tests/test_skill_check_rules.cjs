const test = require('node:test');
const assert = require('node:assert/strict');
const rules = require('../static/skill_check_rules.js');
const fs = require('node:fs');
const vm = require('node:vm');

test('each hit multiplies initial speed by 1.1 and zone width by 0.75', () => {
    for (const difficulty of [5, 10, 15, 20, 25, 30]) {
        const initialSpeed = rules.speed(difficulty, 0);
        const initialWidth = rules.zone(difficulty, 0, null, () => .2).width;
        for (let successes = 1; successes <= 6; successes++) {
            assert.ok(Math.abs(rules.speed(difficulty, successes) / rules.speed(difficulty, successes - 1) - 1.1) < 1e-10);
            assert.ok(Math.abs(rules.zone(difficulty, successes, null, () => .2).width / initialWidth - .75 ** successes) < 1e-10);
            assert.ok(rules.speed(difficulty, successes) > initialSpeed);
        }
    }
});

test('zone stays inside the track and relocates even with repeated random input', () => {
    let previous = null;
    for (let successes = 0; successes <= 6; successes++) {
        const zone = rules.zone(30, successes, previous, () => 0);
        assert.ok(zone.left >= 0 && zone.left + zone.width <= 100);
        if (previous !== null) assert.notEqual(zone.left, previous);
        previous = zone.left;
    }
    const right = rules.zone(5, 0, null, () => 1);
    assert.equal(right.left + right.width, 100);
});

test('hit detection uses both edges of the relocated zone', () => {
    const zone = {left: 40, width: 10};
    for (const position of [40, 45, 50]) assert.equal(rules.isHit(position, zone), true);
    for (const position of [0, 10, 39.99, 50.01, 100]) assert.equal(rules.isHit(position, zone), false);
});

test('controller keeps zone on polling/misses, accelerates on confirmed hits and resets for a new check', () => {
    const source = fs.readFileSync(require.resolve('../static/lobby.js'), 'utf8');
    const start = source.indexOf('    class SkillCheckController {');
    const end = source.indexOf('    class SkillCheckMenu {', start);
    assert.ok(start >= 0 && end > start);
    let randomCalls = 0;
    let frames = 0;
    const context = {
        window: {CURRENT_USER_ID: 7, requestAnimationFrame: () => ++frames, cancelAnimationFrame() {},
            SkillCheckRules: {...rules, zone: (d, s, left) => {
                randomCalls++;
                return rules.zone(d, s, left, () => .3);
            }}},
        performance: {now: () => 1000}, console, SKILL_CHECK_TIME_LIMIT: 30,
    };
    vm.runInNewContext(source.slice(start, end) + '\nthis.Controller = SkillCheckController;', context);
    const controller = Object.create(context.Controller.prototype);
    Object.assign(controller, {current: null, successZone: {style: {}}, phase: 0, rafId: null,
        renderDifficulty() {}, renderProgress() {}, renderTimer() {}, openOverlay() {}, hideOverlay() {}});
    const initial = {id: 'first', target_user_id: 7, status: 'active', difficulty: 15, successes: 0, failures: 0};
    controller.renderStatus(initial);
    const width = controller.zoneState.width;
    const left = controller.zoneState.left;
    const speed = controller.baseSpeed;
    controller.renderStatus({...initial});
    assert.equal(randomCalls, 1);
    assert.equal(controller.zoneState.left, left);
    controller.renderStatus({...initial, failures: 1});
    assert.equal(randomCalls, 1);
    controller.renderStatus({...initial, failures: 1, successes: 1});
    assert.equal(randomCalls, 2);
    assert.equal(controller.zoneState.width, width * .75);
    assert.ok(Math.abs(controller.baseSpeed - speed * 1.1) < 1e-10);
    assert.notEqual(controller.zoneState.left, left);
    controller.renderStatus(initial); // delayed poll must not undo the hit
    assert.equal(controller.current.successes, 1);
    controller.renderStatus({...initial, id: 'second'});
    assert.equal(controller.zoneState.width, width);
    assert.equal(controller.baseSpeed, speed);
    assert.equal(controller.phase, 0);
});
