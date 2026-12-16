const test=require('node:test');
const assert=require('node:assert/strict');
const tables=require('../static/rule_tables.js');
const escape=value=>value.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
test('table data round-trips pipes, backslashes and empty cells',()=>{
    const data=[['Name','Value'],['a | b','\\path'],['','last']];
    assert.deepEqual(tables.tables(tables.serialize(data))[0].rows,data);
});
test('mixed text and multiple tables render safely and preserve text',()=>{
    const source='Before\n'+tables.serialize([['A','B'],['<script>alert(1)</script>','x']])+'Between\n'+tables.serialize([['C'],['D']])+'After';
    const blocks=tables.tables(source);
    assert.equal(blocks.length,2);
    const html=tables.render(source,escape);
    assert.ok(html.includes('Before')&&html.includes('Between')&&html.includes('After'));
    assert.ok(html.includes('&lt;script&gt;'));
    assert.ok(!html.includes('<script>'));
    assert.equal((html.match(/<table /g)||[]).length,2);
});
test('plain text and malformed table syntax remain plain text',()=>{
    for(const source of ['Text','| just | text |','| A | B |\n| --- |\n| C |']){
        assert.equal(tables.tables(source).length,0);
        assert.equal(tables.render(source,escape),escape(source));
    }
});
