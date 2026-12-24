// No browser dependencies: deterministic test of the actual inline JS via a minimal DOM fixture.
// This complements, not replaces, real-browser accessibility and responsive layout testing.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const html = fs.readFileSync(__dirname + '/index.html', 'utf8');
class Node {
  constructor() { this.children=[]; this.hidden=false; this.textContent=''; this.disabled=false; this.attrs={}; this.listeners={}; }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  setAttribute(k,v) { this.attrs[k]=v; }
  addEventListener(k,f) { this.listeners[k]=f; }
  click() { if(!this.disabled)this.listeners.click(); }
}
const ids=[...html.matchAll(/\bid="([^"]+)"/g)].map(x=>x[1]);
assert.equal(new Set(ids).size,ids.length);
const elements=Object.fromEntries(ids.map(id=>[id,new Node()]));
const buttons=['policy','expense','blocked'].map(s=>Object.assign(new Node(),{dataset:{scenario:s}}));
const document={getElementById:id=>elements[id],querySelectorAll:()=>buttons,createElement:()=>new Node(),createTextNode:text=>text};
const script=html.match(/<script>([\s\S]*)<\/script>/)[1];
vm.runInNewContext(script,{document});
const e=id=>elements[id];
const click=id=>e(id).click();
click('run'); assert.match(e('answer').textContent,/five|5/);assert.equal(e('cost').textContent,'$0.00147');assert.equal(e('citations').children.length,1);
buttons[1].click();click('run');assert.equal(e('approval').hidden,false);assert.equal(e('cost').textContent,'$0.00180');
click('reject');assert.match(e('answer').textContent,/unapproved/);assert.equal(e('approval').hidden,true);
click('reset');click('run');click('approve');assert.match(e('answer').textContent,/No real transaction/);assert.equal(e('cost').textContent,'$0.00180');
buttons[2].click();click('run');assert.equal(e('cost').textContent,'$0.00000');assert.equal(e('citations').children.length,0);assert.equal(e('approval').hidden,true);assert.match(e('status').textContent,/Blocked/);
assert.match(html,/default-src 'none'/);assert.doesNotMatch(script,/\b(fetch|XMLHttpRequest|WebSocket)\s*\(/);
assert.match(html,/@media\(max-width:780px\)/);
console.log('PASS: actual inline script, synthetic read/approve/reject/block/reset states, citations, arithmetic, no network API references, responsive CSS breakpoint. Real browser rendering not tested by this script.');
