(function (root) {
    'use strict';
    function cells(line) {
        let text = line.trim();
        if (text.startsWith('|')) text = text.slice(1);
        if (text.endsWith('|') && !text.endsWith('\\|')) text = text.slice(0, -1);
        const result = []; let value = '';
        for (let i = 0; i < text.length; i++) {
            if (text[i] === '\\' && ['|', '\\'].includes(text[i + 1])) value += text[++i];
            else if (text[i] === '|') { result.push(value.trim()); value = ''; }
            else value += text[i];
        }
        result.push(value.trim());
        return result;
    }
    function tables(source) {
        const lines = String(source).replace(/\r\n/g, '\n').split('\n');
        const offsets = []; let offset = 0;
        lines.forEach(line => { offsets.push(offset); offset += line.length + 1; });
        const result = [];
        for (let i = 0; i < lines.length - 1; i++) {
            if (!lines[i].trim().startsWith('|')) continue;
            const header = cells(lines[i]);
            const divider = cells(lines[i + 1]);
            if (divider.length !== header.length || !divider.every(cell => /^:?-{3,}:?$/.test(cell))) continue;
            const start = i;
            const rows = [header]; i += 2;
            while (i < lines.length && lines[i].trim().startsWith('|')) {
                const row = cells(lines[i]);
                if (row.length !== header.length) break;
                rows.push(row); i++;
            }
            result.push({start: offsets[start], end: i < lines.length ? offsets[i] : source.length, rows});
            i--;
        }
        return result;
    }
    function serialize(rows) {
        const escape = value => String(value).replace(/\\/g, '\\\\').replace(/\|/g, '\\|').replace(/[\r\n]+/g, ' ');
        const row = cells => '| ' + cells.map(escape).join(' | ') + ' |';
        return [row(rows[0]), row(rows[0].map(() => '---')), ...rows.slice(1).map(row)].join('\n') + '\n';
    }
    function render(source, inline) {
        let result = '', last = 0;
        tables(source).forEach(table => {
            result += inline(source.slice(last, table.start));
            result += '<div class="rules-table-wrap" tabindex="0" role="region" aria-label="Таблиця правил"><table class="rules-table"><thead><tr>';
            result += table.rows[0].map(cell => '<th scope="col">' + inline(cell) + '</th>').join('');
            result += '</tr></thead><tbody>';
            result += table.rows.slice(1).map(row => '<tr>' + row.map(cell => '<td>' + inline(cell) + '</td>').join('') + '</tr>').join('');
            result += '</tbody></table></div>';
            last = table.end;
        });
        return result + inline(source.slice(last));
    }
    function attachEditor(textarea) {
        if (!textarea || textarea.dataset.tableEditor) return;
        textarea.dataset.tableEditor = 'true';
        const details = document.createElement('details');
        details.className = 'rules-table-editor';
        details.innerHTML = '<summary>Створити або редагувати таблицю</summary><label>Таблиця <select data-table-select></select></label>' +
            '<div class="rules-table-controls"><label>Рядки даних <input type="number" min="1" max="30" value="2" data-table-rows></label>' +
            '<label>Стовпці <input type="number" min="1" max="10" value="2" data-table-cols></label>' +
            '<button type="button" data-table-resize>Змінити розмір</button></div>' +
            '<p class="muted">Перший рядок — заголовки. Застосуйте таблицю, потім збережіть картку.</p>' +
            '<div class="rules-table-wrap" data-table-grid></div><button type="button" data-table-apply>Застосувати таблицю</button><span role="status" data-table-status></span>';
        textarea.insertAdjacentElement('afterend', details);
        const select = details.querySelector('[data-table-select]');
        const rowCount = details.querySelector('[data-table-rows]');
        const colCount = details.querySelector('[data-table-cols]');
        const grid = details.querySelector('[data-table-grid]');
        const status = details.querySelector('[data-table-status]');
        let data = [['', ''], ['', ''], ['', '']];
        const refreshOptions = () => {
            const current = select.value;
            select.replaceChildren(new Option('Нова таблиця', 'new'));
            tables(textarea.value).forEach((table, i) => select.add(new Option('Таблиця ' + (i + 1), String(i))));
            select.value = Array.from(select.options).some(option => option.value === current) ? current : 'new';
        };
        const draw = () => {
            grid.replaceChildren();
            const table = document.createElement('table');
            data.forEach((row, r) => {
                const tr = table.insertRow();
                row.forEach((value, c) => {
                    const cell = tr.insertCell();
                    const input = document.createElement('input');
                    input.type = 'text'; input.maxLength = 300; input.value = value;
                    input.setAttribute('aria-label', (r === 0 ? 'Заголовок' : 'Рядок ' + r) + ', стовпець ' + (c + 1));
                    input.addEventListener('input', () => {data[r][c] = input.value;});
                    cell.append(input);
                });
            });
            grid.append(table);
        };
        select.addEventListener('change', () => {
            const selected = tables(textarea.value)[Number(select.value)];
            data = select.value !== 'new' && selected ? selected.rows.map(row => [...row]) : [['', ''], ['', ''], ['', '']];
            rowCount.value = Math.max(1, data.length - 1); colCount.value = data[0].length;
            draw(); status.textContent = '';
        });
        details.querySelector('[data-table-resize]').addEventListener('click', () => {
            const rows = Math.min(30, Math.max(1, Math.trunc(Number(rowCount.value) || 2)));
            const cols = Math.min(10, Math.max(1, Math.trunc(Number(colCount.value) || 2)));
            rowCount.value = rows; colCount.value = cols;
            data = Array.from({length: rows + 1}, (_, r) => Array.from({length: cols}, (_, c) => data[r]?.[c] || ''));
            draw();
        });
        details.querySelector('[data-table-apply]').addEventListener('click', () => {
            const existing = select.value === 'new' ? null : tables(textarea.value)[Number(select.value)];
            const table = serialize(data);
            const start = existing ? existing.start : textarea.selectionStart;
            const end = existing ? existing.end : textarea.selectionEnd;
            const replacement = existing ? table : '\n\n' + table + '\n';
            const next = textarea.value.slice(0, start) + replacement + textarea.value.slice(end);
            if (next.length > 9999) { status.textContent = 'Картка перевищує ліміт 9999 символів.'; return; }
            textarea.value = next;
            textarea.dispatchEvent(new Event('input', {bubbles: true}));
            const tableIndex = tables(next).findIndex(table => table.start === start + (existing ? 0 : 2));
            if (tableIndex >= 0) select.value = String(tableIndex);
            status.textContent = 'Таблицю застосовано. Збережіть картку.';
        });
        textarea.addEventListener('input', refreshOptions);
        textarea.form?.addEventListener('reset', () => setTimeout(() => {
            select.value = 'new'; refreshOptions(); data = [['', ''], ['', ''], ['', '']]; draw(); status.textContent = '';
        }, 0));
        refreshOptions(); draw();
    }
    const api = {cells, tables, serialize, render, attachEditor};
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    else root.RuleTables = api;
})(typeof window !== 'undefined' ? window : globalThis);
