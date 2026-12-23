const LEVEL_ORDER = ['BR', '0', '1', '2', '3', '4', '5', '6', '7'];
const abilityTypeLabels = {
    Passive: 'Пасивна',
    Active: 'Активна',
};
const distanceLabels = {
    SELF: 'На себе',
    INT_METERS: 'м.',
};

const tabsEl = document.querySelector('[data-skill-tabs]');
const subclassesEl = document.querySelector('[data-skill-subclasses]');
const gridEl = document.querySelector('[data-skill-grid]');
const hintEl = document.querySelector('[data-skill-hint]');
const tooltipEl = document.getElementById('skill-tooltip');
const detailEl = document.querySelector('[data-skill-detail]');
const detailTitleEl = document.querySelector('[data-skill-detail-title]');
const detailStatusEl = document.querySelector('[data-skill-detail-status]');
const detailListEl = document.querySelector('[data-skill-detail-list]');
const detailRequirementsEl = document.querySelector('[data-skill-detail-requirements]');
const detailDescriptionEl = document.querySelector('[data-skill-detail-description]');

let treeData = null;
let activeSkillIds = new Set();
let currentCategoryIndex = 0;
let currentSubclassIndex = 0;
let hintTimeout = null;
let lastSelectedSkill = null;
const HOLD_DURATION_MS = 1500;

function showHint(message) {
    if (!hintEl) {
        return;
    }
    hintEl.textContent = message;
    hintEl.classList.toggle('is-visible', Boolean(message));
    if (hintTimeout) {
        clearTimeout(hintTimeout);
    }
    hintTimeout = setTimeout(() => {
        hintEl.textContent = '';
        hintEl.classList.remove('is-visible');
    }, 2400);
}

function formatDistance(skill) {
    if (skill.distance_type === 'SELF') {
        return 'На себе';
    }
    if (skill.distance_type === 'INT_METERS' && skill.distance_int !== null && skill.distance_int !== undefined) {
        return `${skill.distance_int} м.`;
    }
    return '-';
}

function formatOptionalSeconds(value) {
    if (value === null || value === undefined || value === '') {
        return '-';
    }
    return `${value} с.`;
}

function createDetailRow(label, value) {
    const wrapper = document.createElement('div');
    const term = document.createElement('dt');
    const desc = document.createElement('dd');
    term.textContent = label;
    desc.textContent = value;
    wrapper.appendChild(term);
    wrapper.appendChild(desc);
    return wrapper;
}

function resolveSkillStatus(skill) {
    if (!skill.id) {
        return 'Не створено';
    }
    if (activeSkillIds.has(skill.id)) {
        return 'Активна';
    }
    if (!skill.is_enabled) {
        return 'Заблокована';
    }
    return 'Доступна';
}

function renderSkillDetail(skill) {
    if (!detailEl) {
        return;
    }
    if (!skill) {
        if (detailTitleEl) {
            detailTitleEl.textContent = 'Оберіть навичку';
        }
        if (detailStatusEl) {
            detailStatusEl.textContent = 'Натисніть на вузол, щоб переглянути інформацію.';
        }
        if (detailListEl) {
            detailListEl.innerHTML = '';
        }
        if (detailRequirementsEl) {
            detailRequirementsEl.innerHTML = '';
        }
        if (detailDescriptionEl) {
            detailDescriptionEl.textContent = '';
        }
        return;
    }

    if (detailTitleEl) {
        detailTitleEl.textContent = skill.name || `Рівень ${skill.level_key}`;
    }
    if (detailStatusEl) {
        detailStatusEl.textContent = `Статус: ${resolveSkillStatus(skill)}`;
    }
    if (detailListEl) {
        detailListEl.innerHTML = '';
        detailListEl.appendChild(createDetailRow('Рівень', skill.level_key));
        detailListEl.appendChild(
            createDetailRow(
                'Вартість',
                skill.cost_int !== null && skill.cost_int !== undefined ? `${skill.cost_int}` : '-',
            ),
        );
        detailListEl.appendChild(
            createDetailRow('Тип', abilityTypeLabels[skill.ability_type] || 'Пасивна'),
        );
        detailListEl.appendChild(createDetailRow('Дистанція', formatDistance(skill)));
        detailListEl.appendChild(
            createDetailRow('Компоненти', skill.components ? skill.components : '-'),
        );
        detailListEl.appendChild(
            createDetailRow('Час активації', formatOptionalSeconds(skill.cast_time_seconds)),
        );
        detailListEl.appendChild(
            createDetailRow('Тривалість', formatOptionalSeconds(skill.duration_seconds)),
        );
    }
    if (detailRequirementsEl) {
        if (Array.isArray(skill.requirements) && skill.requirements.length) {
            const list = document.createElement('ul');
            skill.requirements.forEach((req) => {
                if (!req.req_value) {
                    return;
                }
                const item = document.createElement('li');
                item.textContent = req.req_value;
                list.appendChild(item);
            });
            detailRequirementsEl.innerHTML = '<strong>Вимоги:</strong>';
            detailRequirementsEl.appendChild(list);
        } else {
            detailRequirementsEl.innerHTML = '<strong>Вимоги:</strong> —';
        }
    }
    if (detailDescriptionEl) {
        detailDescriptionEl.textContent = skill.description ? skill.description : 'Опис відсутній.';
    }
}

let tipAnchor = null;
if (tooltipEl) document.body.append(tooltipEl);

function showTooltip(button, skill) {
    if (!tooltipEl) return;
    hideTooltip();
    tipAnchor = button;
    const title = document.createElement('strong');
    title.textContent = skill.name || skill.level_key;
    tooltipEl.replaceChildren(title, document.createTextNode(skill.description || 'Опис відсутній.'));
    tooltipEl.scrollTop = 0;
    tooltipEl.setAttribute('aria-hidden', 'false');
    button.setAttribute('aria-describedby', tooltipEl.id);
    positionTooltip();
}

function positionTooltip() {
    if (!tipAnchor) return;
    const box = tipAnchor.getBoundingClientRect();
    const viewport = window.visualViewport;
    const width = viewport?.width ?? document.documentElement.clientWidth;
    const height = viewport?.height ?? window.innerHeight;
    const x = viewport?.offsetLeft || 0;
    const y = viewport?.offsetTop || 0;
    const gap = 10;
    tooltipEl.style.maxWidth = Math.min(400, width - 2 * gap) + 'px';
    tooltipEl.style.maxHeight = height - 2 * gap + 'px';
    const tip = tooltipEl.getBoundingClientRect();
    const left = box.left + (box.width - tip.width) / 2;
    const top = box.bottom + tip.height + 2 * gap <= y + height
        ? box.bottom + gap : box.top - tip.height - gap;
    tooltipEl.style.left = Math.max(x + gap, Math.min(left, x + width - tip.width - gap)) + 'px';
    tooltipEl.style.top = Math.max(y + gap, Math.min(top, y + height - tip.height - gap)) + 'px';
}

function hideTooltip() {
    tipAnchor?.removeAttribute('aria-describedby');
    tipAnchor = null;
    tooltipEl?.setAttribute('aria-hidden', 'true');
}

window.addEventListener('resize', positionTooltip);
window.visualViewport?.addEventListener('resize', positionTooltip);
window.addEventListener('scroll', event => {
    if (event.target !== tooltipEl && tipAnchor) {
        const box = tipAnchor.getBoundingClientRect();
        if (box.bottom < 0 || box.top > window.innerHeight) hideTooltip();
        else positionTooltip();
    }
}, true);
document.addEventListener('keydown', event => {
    if (event.key === 'Escape') hideTooltip();
    if (tipAnchor && tooltipEl.scrollHeight > tooltipEl.clientHeight && ['PageUp', 'PageDown'].includes(event.key)) {
        event.preventDefault();
        tooltipEl.scrollTop += (event.key === 'PageUp' ? -1 : 1) * tooltipEl.clientHeight * .8;
    }
});

function renderTabs() {
    if (!treeData || !tabsEl) {
        return;
    }
    tabsEl.innerHTML = '';
    treeData.categories.forEach((category, index) => {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = `skill-tab ${index === currentCategoryIndex ? 'is-active' : ''}`;
        button.setAttribute('aria-pressed', String(index === currentCategoryIndex));
        button.textContent = category.name;
        button.addEventListener('click', () => {
            currentCategoryIndex = index;
            currentSubclassIndex = 0;
            renderAll();
            tabsEl.children[index].focus({preventScroll: true});
        });
        tabsEl.appendChild(button);
    });
}

function renderSubclasses() {
    if (!treeData || !subclassesEl) {
        return;
    }
    subclassesEl.innerHTML = '';
    const category = treeData.categories[currentCategoryIndex];
    if (!category) {
        return;
    }
    category.subclasses.forEach((subclass, index) => {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = `skill-subclass ${index === currentSubclassIndex ? 'is-active' : ''}`;
        button.setAttribute('aria-pressed', String(index === currentSubclassIndex));
        button.textContent = subclass.name;
        button.addEventListener('click', () => {
            currentSubclassIndex = index;
            renderAll();
            subclassesEl.children[index].focus({preventScroll: true});
        });
        subclassesEl.appendChild(button);
    });
}

const skillAdminLink = document.querySelector('[data-skill-admin]');

function skillEditLink(kind, id, name) {
    const link = document.createElement('a');
    const url = new URL(skillAdminLink.href);
    url.searchParams.set(kind, id);
    link.href = url.href;
    link.className = 'skill-edit-link';
    link.textContent = 'Редагувати';
    link.setAttribute('aria-label', 'Редагувати: ' + name);
    return link;
}

function renderGrid() {
    hideTooltip();
    if (!treeData || !gridEl) {
        return;
    }
    gridEl.innerHTML = '';
    const category = treeData.categories[currentCategoryIndex];
    if (!category) {
        return;
    }
    const subclass = category.subclasses[currentSubclassIndex];
    if (!subclass) {
        return;
    }
    subclass.branches.forEach((branch) => {
        const column = document.createElement('div');
        column.className = 'skill-branch';

        const header = document.createElement('div');
        header.className = 'skill-branch__header';
        header.textContent = branch.name;
        if (skillAdminLink && branch.id) header.append(skillEditLink('branch', branch.id, branch.name));
        column.appendChild(header);

        const list = document.createElement('div');
        list.className = 'skill-branch__nodes';

        branch.skills.forEach((skill) => {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'skill-node';
            if (!skill.id || !skill.is_enabled) {
                button.classList.add('skill-node--disabled');
            }
            if (!skill.id) {
                button.classList.add('skill-node--missing');
            }
            if (skill.id && activeSkillIds.has(skill.id)) {
                button.classList.add('skill-node--active');
            }
            if (skill === lastSelectedSkill) button.classList.add('is-selected');
            button.dataset.skillId = skill.id || '';
            button.dataset.levelKey = skill.level_key;
            const label = skill.id && skill.name ? skill.name : skill.level_key;
            const holdIndicator = document.createElement('span');
            holdIndicator.className = 'skill-node__hold';
            const labelSpan = document.createElement('span');
            labelSpan.className = 'skill-node__label';
            labelSpan.textContent = label;
            button.appendChild(holdIndicator);
            button.appendChild(labelSpan);

            button.setAttribute('aria-pressed', String(activeSkillIds.has(skill.id)));
            button.addEventListener('pointerenter', event => {
                if (event.pointerType !== 'touch') showTooltip(button, skill);
            });
            button.addEventListener('pointerleave', hideTooltip);
            button.addEventListener('focus', () => {
                if (button.matches(':focus-visible')) showTooltip(button, skill);
            });
            button.addEventListener('blur', hideTooltip);

            let holdTimer = null;
            let holdClass = null;
            const clearHold = () => {
                if (holdTimer) {
                    clearTimeout(holdTimer);
                    holdTimer = null;
                }
                button.classList.remove('is-holding');
                if (holdClass) {
                    button.classList.remove(holdClass);
                    holdClass = null;
                }
            };

            button.addEventListener('click', () => {
                hideTooltip();
                lastSelectedSkill = skill;
                renderSkillDetail(skill);
                gridEl.querySelector('.is-selected')?.classList.remove('is-selected');
                button.classList.add('is-selected');
                if (window.matchMedia('(max-width: 900px)').matches) {
                    detailEl.focus();
                    detailEl.scrollIntoView({block: 'start'});
                }
            });

            const beginHold = (event) => {
                if (!skill.id || !skill.is_enabled) {
                    return;
                }
                event.preventDefault();
                clearHold();
                const isActive = activeSkillIds.has(skill.id);
                holdClass = isActive ? 'hold-drain' : 'hold-fill';
                button.classList.add(holdClass);
                requestAnimationFrame(() => button.classList.add('is-holding'));
                holdTimer = setTimeout(async () => {
                    holdTimer = null;
                    await toggleSkill(skill.id, !isActive);
                    clearHold();
                }, HOLD_DURATION_MS);
            };
            button.addEventListener('pointerdown', event => {
                if (event.button === 0) beginHold(event);
            });
            button.addEventListener('keydown', event => {
                if (event.key === ' ' && !event.repeat) beginHold(event);
                if (event.key === 'Escape') clearHold();
            });
            button.addEventListener('keyup', event => {
                if (event.key === ' ') clearHold();
            });
            button.addEventListener('blur', clearHold);

            button.addEventListener('pointerup', (event) => {
                if (event.button !== 0) {
                    return;
                }
                clearHold();
            });
            button.addEventListener('pointerleave', clearHold);
            button.addEventListener('pointercancel', clearHold);
            if (skillAdminLink && skill.id) {
                const row = document.createElement('div');
                row.className = 'skill-node-row';
                row.append(button, skillEditLink('skill', skill.id, label));
                list.append(row);
            } else {
                list.append(button);
            }
        });

        column.appendChild(list);
        gridEl.appendChild(column);
    });
}

function renderAll() {
    renderTabs();
    renderSubclasses();
    renderGrid();
    if (lastSelectedSkill) {
        renderSkillDetail(lastSelectedSkill);
    }
}

async function toggleSkill(skillId, isActive) {
    try {
        const response = await fetch('/api/skills/toggle', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                profile_id: window.SKILL_PROFILE_ID,
                skill_id: skillId,
                is_active: isActive,
            }),
        });
        if (!response.ok) {
            const payload = await response.json().catch(() => ({}));
            if (payload.error === 'locked') {
                showHint('Locked: активуй попередні рівні.');
                return;
            }
            showHint('Не вдалося оновити навичку.');
            return;
        }
        const payload = await response.json();
        if (Array.isArray(payload.branch_skill_ids)) {
            payload.branch_skill_ids.forEach((id) => activeSkillIds.delete(id));
        }
        if (Array.isArray(payload.active_skill_ids)) {
            payload.active_skill_ids.forEach((id) => activeSkillIds.add(id));
        }
        const keyboard = document.activeElement?.dataset.skillId === String(skillId);
        renderGrid();
        if (lastSelectedSkill) renderSkillDetail(lastSelectedSkill);
        if (keyboard) gridEl.querySelector(`[data-skill-id="${skillId}"]`)?.focus({preventScroll: true});
    } catch (error) {
        showHint('Помилка мережі.');
    }
}

async function loadSkills() {
    const [treeResponse, stateResponse] = await Promise.all([
        fetch('/api/skills/tree'),
        fetch(`/api/skills/state?profile_id=${window.SKILL_PROFILE_ID}`),
    ]);
    if (!treeResponse.ok || !stateResponse.ok) {
        showHint('Не вдалося завантажити дані.');
        return;
    }
    treeData = await treeResponse.json();
    const state = await stateResponse.json();
    activeSkillIds = new Set(state.active_skill_ids || []);
    renderAll();
}

if (tabsEl && subclassesEl && gridEl) {
    loadSkills();
}
