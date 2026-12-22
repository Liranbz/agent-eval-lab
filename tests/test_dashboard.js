// Dependency-free smoke test of DOM construction, filtering and pair selection.
// It is a minimal test double, not a browser or visual rendering test.
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
class Element{
 constructor(tag){this.tag=tag;this.children=[];this.style={};this.attrs={};this.events={};this.value='';this.textContent='';this.hidden=false;}
 append(...items){this.children.push(...items)}
 replaceChildren(...items){this.children=items}
 setAttribute(k,v){this.attrs[k]=v}
 addEventListener(k,fn){this.events[k]=fn}
}
const ids=new Map();
const document={getElementById:id=>{if(!ids.has(id))ids.set(id,new Element('div'));return ids.get(id)},createElement:tag=>new Element(tag),createTextNode:t=>t};
document.getElementById('scenario').value='all';document.getElementById('outcome').value='all';
const report=JSON.parse(fs.readFileSync('docs/runtime/results.json','utf8'));
const script=fs.readFileSync('docs/runtime/app.js','utf8');
const context={document,fetch:()=>Promise.resolve({ok:true,json:()=>Promise.resolve(report)})};
vm.runInNewContext(script,context);
setImmediate(()=>{
 const el=id=>ids.get(id);
 assert.equal(el('metrics').children.length,4);
 assert.equal(el('comparison').children.length,5);
 assert.equal(el('cases').children.length,27);
 assert.equal(el('trace').children.length,2);
 assert.equal(el('load-status').hidden,true);
 el('outcome').value='improved';el('outcome').events.change();
 assert.equal(el('cases').children.length,12);
 el('cases').children[1].onclick();
 assert.equal(el('cases').children[1].attrs['aria-pressed'],'true');
 el('search').value='not a real case';el('search').events.input();
 assert.equal(el('cases').children.length,0);
 assert.equal(el('case-title').textContent,'No matching cases');
 console.log('Dashboard smoke test passed: metrics, filtering, selection, empty state.');
});
