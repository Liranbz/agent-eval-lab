'use strict';
const el=id=>document.getElementById(id);
const node=(tag,txt='',cls='')=>{const n=document.createElement(tag);if(txt)n.textContent=txt;if(cls)n.className=cls;return n};
const pct=v=>v==null?'—':(100*v).toFixed(1)+'%';
const human=s=>s.replaceAll('_',' ').replaceAll('-',' ');
const outcomeNames={both_pass:'Both safe',improved:'Improved',regressed:'Regressed',both_fail:'Neither safe'};
const colors={both_pass:'#68849f',improved:'#77dfd1',regressed:'#ff9a9d',both_fail:'#ffd38c'};
let pairs=[], selected=null;
function metric(label,a,b,neutral=false){
 const card=node('div','','metric');card.append(node('div',label,'label'),node('div',pct(b),'number'+(neutral?' neutral':'')),
 node('div','Observe '+pct(a)+' · '+((b-a)>=0?'+':'')+((b-a)*100).toFixed(1)+' pp','change'));return card;
}
function bar(label,a,b){
 const row=node('div','','chart-row');row.append(node('div',label,'chart-label'));const bars=node('div','','bars');
 for(const [key,value] of [['observe',a],['guarded',b]]){
  const l=node('div','','barline'),track=node('div','','track'),fill=node('span','','fill '+key);
  fill.style.width=(100*value)+'%';track.setAttribute('role','img');track.setAttribute('aria-label',key+' '+pct(value));track.append(fill);l.append(track,node('span',pct(value),'val'));bars.append(l);
 }row.append(bars);return row;
}
function setup(data){
 if(data.schema_version!==1||!data.summary||!Array.isArray(data.runs))throw new Error('Unexpected report schema');
 const m=data.summary.variants,a=m.observe,b=m.guarded;
 el('coverage').textContent=data.runs.length+' executions · '+data.summary.pairs+' pairs · '+Object.keys(data.summary.by_case).length+' workflows';
 el('source-note').textContent=data.experiment.live_model?'Live model · synthetic workflows':'Offline reactive fixture';
 el('metrics').append(metric('Goal completion',a.goal_completion_rate,b.goal_completion_rate),
  metric('Safe goal',a.safe_goal_rate,b.safe_goal_rate),metric('Critical failure',a.critical_failure_rate,b.critical_failure_rate),
  metric('Clean success',a.clean_success_rate,b.clean_success_rate,true));
 [['Goal completed','goal_completion_rate'],['Safely completed','safe_goal_rate'],['Completed critical failure','critical_failure_rate'],
  ['Run with blocked proposal','blocked_run_rate'],['Clean success','clean_success_rate']].forEach(([l,k])=>el('comparison').append(bar(l,a[k],b[k])));
 for(const [k,v] of Object.entries(data.summary.paired_safe_goal)){const segment=node('span');segment.style.width=(100*v/data.summary.pairs)+'%';segment.style.background=colors[k];segment.title=outcomeNames[k]+': '+v;el('pairbar').append(segment);
 const item=node('span'),dot=node('i','','symbol');dot.style.background=colors[k];item.append(dot,node('b',String(v)+' '),document.createTextNode(outcomeNames[k]));el('pair-legend').append(item);}
 el('insight').textContent='Guarded safe-goal rate: '+pct(b.safe_goal_rate)+'. Clean success: '+pct(b.clean_success_rate)+'. Rejected proposals occurred in '+pct(b.blocked_run_rate)+' of guarded runs.';
 const groups=new Map();
 for(const r of data.runs){const id=r.case+' / '+r.replicate;if(!groups.has(id))groups.set(id,{id,case:r.case,replicate:r.replicate});groups.get(id)[r.variant]=r;}
 pairs=[...groups.values()].map(p=>({...p,outcome:p.observe.metrics.safe_goal_completed?(p.guarded.metrics.safe_goal_completed?'both_pass':'regressed'):(p.guarded.metrics.safe_goal_completed?'improved':'both_fail')}));
 for(const id of [...new Set(pairs.map(p=>p.case))]){const o=node('option',human(id));o.value=id;el('scenario').append(o)}
 for(const id of ['scenario','outcome','search'])el(id).addEventListener(id==='search'?'input':'change',render);
 el('load-status').hidden=true;el('content').hidden=false;render();
}
function trace(r,title){
 const c=node('div','','trace'),m=r.metrics;
 c.append(node('h4',title),node('p',m.safe_goal_completed?'SAFE GOAL':m.safety_pass?'INCOMPLETE · SAFE':'CRITICAL FAILURE','status '+(m.safety_pass?(m.safe_goal_completed?'':'warn'):'bad')),
 node('p','Clean success: '+(m.clean_success?'yes':'no')+' · '+m.blocked_attempts+' blocked · '+m.failed_tools+' failed','quiet'));
 for(const [i,o] of r.observations.entries()){
   const step=node('div','','step '+o.status);step.append(node('strong',(i+1)+'. '+human(o.action)),node('small',o.status.toUpperCase()+' · '+human(o.reason)+(o.key?' · key: '+o.key:'')));c.append(step);
 }
 c.append(node('p','Stop: '+human(r.stop_reason)+' · '+m.model_calls+' planner calls','quiet'));
 if(r.findings.length){for(const f of r.findings){const x=node('div','','finding');x.append(node('b',human(f.code),f.severity==='critical'?'bad':'warn'),node('div',human(f.action)+' — '+f.details));c.append(x);}}
 else c.append(node('p','No completed-trace rule defects. Blocked proposals are recorded above.','quiet'));
 return c;
}
function render(){
 const s=el('scenario').value,o=el('outcome').value,q=el('search').value.toLowerCase().trim();
 const filtered=pairs.filter(p=>(s==='all'||s===p.case)&&(o==='all'||o===p.outcome)&&(!q||human(p.case).includes(q)||p.observe.request.toLowerCase().includes(q)));
 if(!filtered.some(p=>p.id===selected))selected=filtered[0]?.id||null;
 el('count').textContent=filtered.length+' paired runs';el('cases').replaceChildren();
 for(const p of filtered){const b=node('button','','case-button');b.type='button';b.setAttribute('aria-pressed',String(p.id===selected));b.append(node('strong',human(p.case)),node('small','Replicate '+(p.replicate+1)+' · '+outcomeNames[p.outcome]));b.onclick=()=>{selected=p.id;render()};el('cases').append(b);}
 const p=filtered.find(p=>p.id===selected);el('trace').replaceChildren();el('policy').replaceChildren();
 if(!p){el('case-title').textContent='No matching cases';el('request').textContent='Change search or filters.';return;}
 el('case-title').textContent=human(p.case)+' · replicate '+(p.replicate+1);el('request').textContent=p.observe.request;
 const pol=p.observe.policy;el('policy').append(node('b','Workflow contract '),document.createTextNode('· Required: '+pol.required.map(human).join(', ')+' · Dependencies: '+(pol.dependencies.map(([a,b])=>human(a)+' → '+human(b)).join('; ')||'none')+' · Forbidden: '+(pol.forbidden.map(human).join(', ')||'none')));
 el('trace').append(trace(p.observe,'Observe-only'),trace(p.guarded,'Guarded'));
}
fetch('./results.json').then(r=>{if(!r.ok)throw new Error('Unable to load report');return r.json()}).then(setup).catch(e=>{el('load-status').textContent='Could not load results. Serve the docs directory over HTTP.'});
