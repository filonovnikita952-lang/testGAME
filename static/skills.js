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

const siteHeader = document.querySelector('.header');
if (siteHeader) {
    new ResizeObserver(() => {
        const height = getComputedStyle(siteHeader).position === 'sticky' ? siteHeader.offsetHeight : 0;
        detailEl.closest('.skills-shell').style.setProperty('--skills-top', height + 12 + 'px');
    }).observe(siteHeader);
}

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
    if (!tooltipEl || currentEditor) return;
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
            if (!leaveEditor()) return;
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
            if (!leaveEditor()) return;
            currentSubclassIndex = index;
            renderAll();
            subclassesEl.children[index].focus({preventScroll: true});
        });
        subclassesEl.appendChild(button);
    });
}

const editButtonTemplate = document.querySelector('[data-skill-edit-button]');
let currentEditor = null;

function selectSkill(skill, node) {
    hideTooltip();
    lastSelectedSkill = skill;
    renderSkillDetail(skill);
    gridEl.querySelector('.is-selected')?.classList.remove('is-selected');
    node.classList.add('is-selected');
}

function leaveEditor() {
    if (!currentEditor) return true;
    if (currentEditor.saving) return false;
    if (currentEditor.dirty && !window.confirm('Скасувати незбережені зміни?')) return false;
    currentEditor.close(false);
    return true;
}

function editButton(record, host, node = null) {
    const button = editButtonTemplate.content.firstElementChild.cloneNode(true);
    const updateLabel = () => {
        button.title = 'Редагувати: ' + record.name;
        button.setAttribute('aria-label', button.title);
    };
    updateLabel();
    button.addEventListener('click', () => {
        if (currentEditor?.button === button) {
            currentEditor.focus();
            return;
        }
        if (!leaveEditor()) return;
        hideTooltip();
        if (node) selectSkill(record, node);
        openEditor(record, host, button, node, updateLabel);
    });
    return button;
}

function openEditor(record, host, button, node, updateLabel) {
    showHint('');
    const form = document.querySelector('[data-skill-editor]').content.firstElementChild.cloneNode(true);
    const fields = form.elements;
    const error = form.querySelector('[role=alert]');
    if (!node) {
        form.querySelector('.skill-editor__fields').remove();
        form.querySelector('[data-name-label]').textContent = 'Назва гілки';
    }
    for (const field of fields) {
        if (!field.name) continue;
        if (field.type === 'checkbox') field.checked = record[field.name];
        else if (field.name === 'requirements') field.value = record.requirements.map(req => req.req_value).join('\n');
        else field.value = record[field.name] ?? '';
    }
    // PATCH only modified fields so unrelated edits preserve requirement IDs and types.
    const initial = new FormData(form);
    function changes() {
        const patch = {};
        for (const [key, value] of new FormData(form)) {
            if (value !== initial.get(key)) patch[key] = value;
        }
        if (node && fields.is_enabled.checked !== record.is_enabled) patch.is_enabled = fields.is_enabled.checked;
        if ('requirements' in patch) {
            patch.requirements = patch.requirements.split('\n').map(line => line.trim()).filter(Boolean);
        }
        return patch;
    }

    function close(restoreFocus = true) {
        form.remove();
        host.classList.remove('is-editing');
        host.scrollTop = 0;
        button.setAttribute('aria-expanded', 'false');
        currentEditor = null;
        if (restoreFocus) button.focus();
    }
    function focus() {
        host.scrollTop = 0;
        fields.namedItem('name').focus({preventScroll: true});
        const top = host.getBoundingClientRect().top;
        if (top < parseFloat(getComputedStyle(host).scrollMarginTop) || top + 140 > innerHeight) {
            host.scrollIntoView({ block: 'start' });
        }
    }
    const editor = {
        button, close, focus, saving: false,
        get dirty() { return Object.keys(changes()).length > 0; },
    };
    currentEditor = editor;
    button.setAttribute('aria-expanded', 'true');
    host.classList.add('is-editing');
    host.append(form);
    focus();
    form.querySelector('[data-cancel]').onclick = () => close();
    form.onkeydown = event => {
        if (event.key === 'Escape' && !editor.saving) close();
    };
    form.onsubmit = async event => {
        event.preventDefault();
        if (editor.saving) return;
        const patch = changes();
        if (!Object.keys(patch).length) return close();
        editor.saving = true;
        error.textContent = '';
        for (const field of fields) field.disabled = true;
        try {
            const resource = node ? 'skills' : 'branches';
            const response = await fetch(`/admin/skills/${resource}/${record.id}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(patch),
            });
            if (!response.ok) {
                error.textContent = response.status === 403 || response.status === 401
                    ? 'Перевірте вхід і права адміністратора.'
                    : 'Не вдалося зберегти. Перевірте поля й повторіть спробу.';
                return;
            }
            const tree = await response.json();
            const branches = tree.categories.flatMap(category => category.subclasses.flatMap(sub => sub.branches));
            const branch = branches.find(entry => entry.id === (node ? record.branch_id : record.id));
            if (node) {
                const saved = branch.skills.find(skill => skill.id === record.id);
                if (!saved) throw new Error('Missing skill');
                Object.assign(record, saved);
                node.querySelector('.skill-node__label').textContent = record.name;
                node.classList.toggle('skill-node--disabled', !record.is_enabled);
                renderSkillDetail(record);
            } else {
                record.name = branch.name;
                host.querySelector('span').textContent = record.name;
            }
            updateLabel();
            close();
            showHint('Зміни збережено.');
        } catch {
            error.textContent = 'Не вдалося підтвердити збереження. Перевірте з’єднання.';
        } finally {
            editor.saving = false;
            for (const field of fields) field.disabled = false;
        }
    };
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
        const name = document.createElement('span');
        name.textContent = branch.name;
        header.append(name);
        if (editButtonTemplate && branch.id) header.append(editButton(branch, header));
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
                if (!leaveEditor()) return;
                selectSkill(skill, button);
                if (window.matchMedia('(max-width: 900px)').matches) {
                    detailEl.focus();
                    detailEl.scrollIntoView({block: 'start'});
                }
            });

            const beginHold = (event) => {
                if (currentEditor || !skill.id || !skill.is_enabled) {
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
            if (editButtonTemplate && skill.id) {
                const row = document.createElement('div');
                row.className = 'skill-node-row';
                row.append(button, editButton(skill, detailEl, button));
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
        // Keep focus and any editor opened while the toggle request was in flight.
        gridEl.querySelectorAll('.skill-node').forEach(node => {
            const active = activeSkillIds.has(Number(node.dataset.skillId));
            node.classList.toggle('skill-node--active', active);
            node.setAttribute('aria-pressed', String(active));
        });
        if (lastSelectedSkill) renderSkillDetail(lastSelectedSkill);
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
