'use strict';
const $=s=>document.querySelector(s);
function el(tag,cls='',value=''){
  const n=document.createElement(tag);
  if(cls)n.className=cls;
  if(value!=='')n.textContent=value;
  return n;
}
function icon(name){
  const ns='http://www.w3.org/2000/svg', s=document.createElementNS(ns,'svg'), u=document.createElementNS(ns,'use');
  s.setAttribute('aria-hidden','true');
  u.setAttribute('href','#i-'+name); s.append(u); return s;
}
function button(label,fn,cls=''){
  const b=el('button',cls,label); b.type='button'; b.onclick=fn; return b;
}
function link(label,url,cls=''){
  const a=el('a',cls,label);
  if(/^https?:\/\//i.test(url))a.href=url;
  a.target='_blank'; a.rel='noopener noreferrer nofollow'; return a;
}
function read(k,d){try{return localStorage.getItem(k)??d}catch{return d}}
function write(k,v){try{localStorage.setItem(k,v)}catch{toast('Changes will last for this visit only.')}}
let saved=new Set();
try{saved=new Set(JSON.parse(read('radar.saved','[]')))}catch{}
function theme(dark){
  document.documentElement.classList.toggle('dark',dark);
  $('#theme').replaceChildren(icon(dark?'sun':'moon'));
  $('#theme').ariaLabel='Use '+(dark?'light':'dark')+' mode';
}
theme(read('radar.theme','light')==='dark');
$('#theme').onclick=()=>{const dark=!document.documentElement.classList.contains('dark');theme(dark);write('radar.theme',dark?'dark':'light')};
let timer;
function toast(message){
  const n=$('#toast');(panel.open?panel:document.body).append(n);n.textContent=message;n.hidden=false;clearTimeout(timer);
  timer=setTimeout(()=>n.hidden=true,2600);
}
const defaults={q:'',cat:'',lane:'all',sort:'mix',source:'',region:'',type:'',h:'336',budget:'',local:'',all:''};
const state={...defaults};
let onlySaved=false, size=15;
const lanes={all:'All',direct:'Direct',market:'Marketplaces',tender:'Tenders'};
const lane=p=>p.deadline?'tender':p.marketplace?'market':'direct';
const type=p=>!p.amounts.length?'unknown':p.amounts.some(s=>/\/hr|\/hour|per hour/i.test(s))?'hourly':'fixed';
const categories={
  'Websites':['web','Websites',/web\s?site|wordpress|wix|shopify|webflow|landing page|storefront|web design/i],
  'Chatbots & voice agents':['voice','Chatbots & voice',/bot\b|voice|receptionist/i],
  'CRM & sales':['crm','CRM & sales',/crm|hubspot|highlevel|salesforce|klaviyo/i],
  'Workflow automation':['flow','Automation',/n8n|automat|zapier|make\.com|workflow/i],
  'AI agents & integrations':['ai','AI & integrations',/\bai\b|claude|gpt|agent|mcp/i],
  'Documents & data':['data','Documents & data',/data|pdf|excel|document/i]
};
function mainCategory(p){
  const key=Object.keys(categories).find(c=>p.categories.includes(c)&&categories[c][2].test(p.title));
  return categories[key||p.categories[0]]||['leads',p.categories[0]||'Project'];
}
function ago(t){
  const m=Math.max(0,Math.floor((Date.now()-Date.parse(t))/60000));
  return m<1?'just now':m<60?m+' min ago':m<1440?Math.floor(m/60)+' hr ago':Math.floor(m/1440)+'d ago';
}
const dateTime=t=>new Date(t).toLocaleString('en-GB',{dateStyle:'medium',timeStyle:'short'});
function meta(p){
  const n=el('div','meta');
  if(lane(p)!=='market')n.append(el('span','direct',lane(p)==='direct'?'Direct':'Tender'));
  n.append(el('span','',p.source));
  if(p.countries.length)n.append(el('span','',p.countries.join(', ')));
  const time=el('span','time',ago(p.published));time.title=dateTime(p.published);time.dataset.time=p.published;n.append(time);
  if(p.replies!=null)n.append(el('span','activity',p.replies+' '+(p.marketplace?(p.replies===1?'bid':'bids'):(p.replies===1?'reply':'replies'))));
  return n;
}
function tags(p,full=false){
  const n=el('div','tags'), [,label]=mainCategory(p);
  const labels=new Set([label,...p.tools,...(full?p.categories.map(c=>categories[c]?.[1]||c):[])]);
  for(const s of [...labels].slice(0,full?12:4))n.append(el('span','',s));
  return n;
}
function price(p){
  if(!p.amounts.length)return el('div','price unknown','Budget not stated');
  const n=el('div','price',p.amounts[0].replace(/\b\d{4,}\b/g,m=>Number(m).toLocaleString('en-GB')).replace(/\s*[-–]\s*/g,' – ').replace(/[,.;]$/,'').replace(/\/hr$/,''));
  n.append(el('small','',[p.currency,p.deadline?'Contract value':type(p)==='hourly'?'Per hour':'Project budget'].filter(Boolean).join(' · ')));
  return n;
}
function bookmark(p,full=false){
  const b=button('',e=>{
    e.stopPropagation();
    if(saved.has(p.id))saved.delete(p.id);else saved.add(p.id);
    toast(saved.has(p.id)?'Lead saved':'Removed from saved');
    write('radar.saved',JSON.stringify([...saved]));sync();
    if(full||onlySaved)render();else updateSaved();
  },'bookmark');
  function sync(){
    const on=saved.has(p.id);
    b.setAttribute('aria-pressed',on);
    b.title=on?'Remove from saved':'Save lead';
    b.setAttribute('aria-label',b.title+' · '+p.title);
    b.replaceChildren(icon('save'));if(full)b.append(on?'Saved':'Save');
  }
  sync();return b;
}
function card(p){
  const art=el('article'),[style]=mainCategory(p),tile=el('div','tile '+style);
  tile.append(icon(style==='leads'?'search':style));
  const copy=el('div','copy'),title=el('h2');
  const cleanTitle=p.title.replace(/^\[hiring\]\s*/i,'').replace(/\s+--\s+\d+$/,'').replace(/\s+[–—]\s+Phase 1 Fixed Price.*$/i,'');
  title.append(button(cleanTitle||p.title,()=>detail(p)));
  copy.append(meta(p),title,tags(p));art.append(tile,copy,price(p),bookmark(p));
  art.onclick=e=>{if(!e.target.closest('button')&&!window.getSelection().toString())detail(p)};
  return art;
}
const panel=$('#panel'), contents=$('#contents');
function show(title,...nodes){
  $('#panelTitle').textContent=title;contents.replaceChildren(...nodes);
  if(!panel.open)panel.showModal();panel.scrollTop=0;$('.close').focus();
}
$('.close').onclick=()=>panel.close();
panel.onclick=e=>{
  const r=panel.getBoundingClientRect();
  if(e.target===panel&&(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom))panel.close();
};
function detail(p){
  const details=el('div','details');details.append(price(p),bookmark(p,true));
  const actions=el('div','actions');
  actions.append(button('Copy link',async()=>{
    try{await navigator.clipboard.writeText(p.url);toast('Original link copied')}catch{window.prompt('Copy the original link',p.url)}
  },'plain'),link('View original ↗',p.url,'primary'));
  show('Project details',meta(p),el('h3','brief',p.title),el('p','',p.excerpt),tags(p,true),details);
  if(p.deadline)contents.append(el('p','hint','Tender closes '+dateTime(p.deadline)+'. Check eligibility in the notice.'));
  if(p.cautions.length)contents.append(el('p','hint',p.cautions.join(' · ')));
  contents.append(actions);
}
function sources(){
  show('Source status',el('p','','Feed published '+dateTime(data.meta.generated)+'. Checks target every 15 minutes. Some sources have longer intervals. A successful check may find no matching requests.'));
  for(const s of data.meta.sources){
    const row=el('div','sourceLine'),n=data.items.filter(i=>i.source===s.name).length;
    row.append(el('span','',s.name+' · '+n),el('span','',(s.ok===s.total?'Checked':s.ok?'Partial':s.limited?'Rate limited':'Unavailable')+(s.checked?' '+ago(new Date(s.checked*1000).toISOString()):'')));
    contents.append(row);
  }
  const note=el('p','hint','Counts include smaller projects. Contains public sector information licensed under the ');
  note.append(link('Open Government Licence v3.0','https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/'),'.');
  contents.append(note);
}
$('#health').onclick=$('#sources').onclick=sources;
$('#about').onclick=$('#aboutFooter').onclick=()=>{
  show('How it works',$('#explain').content.cloneNode(true));$('.viewSources').onclick=sources;
};
function reset(){
  Object.assign(state,defaults);onlySaved=false;change();
}
$('#filters').onclick=()=>{
  const f=$('#filterForm').content.querySelector('form').cloneNode(true);
  for(const name of [...new Set(data.items.map(p=>p.source))].sort())f.elements.source.add(new Option(name,name));
  for(const k of ['region','source','type','h'])f.elements[k].value=state[k];
  f.elements.serious.checked=!state.all;
  for(const k of ['budget','local'])f.elements[k].checked=!!state[k];
  f.querySelector('.reset').onclick=()=>{panel.close();reset()};
  f.onsubmit=e=>{
    e.preventDefault();
    for(const k of ['region','source','type','h'])state[k]=f.elements[k].value||defaults[k];
    for(const k of ['budget','local'])state[k]=f.elements[k].checked?'1':'';
    state.all=f.elements.serious.checked?'':'1';panel.close();change();
  };
  show('Filters',f);
};
function filtered(){
  const words=state.q.toLowerCase().trim().split(/\s+/);
  return data.items.filter(p=>{
    if(onlySaved&&!saved.has(p.id))return false;
    if(p.deadline&&Date.parse(p.deadline)<=Date.now())return false;
    if(Date.now()-Date.parse(p.published)>Number(state.h)*3600000)return false;
    if(state.source&&state.source!==p.source||state.cat&&!p.categories.includes(state.cat))return false;
    if(state.region&&!(state.region==='unknown'?!p.countries.length:p.countries.includes(state.region)))return false;
    if(state.type&&type(p)!==state.type||state.budget&&!p.amounts.length||state.local&&!p.badges.includes('Small business'))return false;
    if(!state.all&&type(p)==='fixed'&&p.budget_usd!=null&&p.budget_usd<data.meta.min_budget)return false;
    const text=[p.title,p.excerpt,p.source,...p.tools,...p.categories,...p.countries].join(' ').toLowerCase();
    return words.every(w=>text.includes(w));
  });
}
function sorted(items){
  const latest=(a,b)=>Date.parse(b.published)-Date.parse(a.published);
  const comparisons={new:latest,score:(a,b)=>b.score-a.score,budget:(a,b)=>(b.budget_usd??-1)-(a.budget_usd??-1),few:(a,b)=>(a.replies??1e9)-(b.replies??1e9)};
  if(Object.hasOwn(comparisons,state.sort))return items.sort((a,b)=>comparisons[state.sort](a,b)||latest(a,b));
  // Keep the timeline moving, reserving periodic slots for other sources.
  items.sort(latest);
  const out=[],seen=new Set();
  while(items.length){
    let i=0;
    if(out.length%4===1&&seen.has(items[0].source)){
      i=items.findIndex(p=>!seen.has(p.source));
      if(i<0)i=items.findIndex(p=>p.source!==out.at(-1).source);
    }
    // When similar marketplace requests cluster, feature another service within the same day.
    if(i===0&&out.length>=2&&state.lane!=='direct'){
      const recent=out.slice(-2).map(p=>mainCategory(p)[0]);
      const top=items[0];
      if(recent.includes(mainCategory(top)[0])){
        i=items.findIndex(p=>p.source===top.source&&Date.parse(top.published)-Date.parse(p.published)<86400000&&!recent.includes(mainCategory(p)[0]));
      }
    }
    const [next]=items.splice(Math.max(0,i),1);seen.add(next.source);out.push(next);
  }
  return out;
}
function updateSaved(){
  $('#savedN').textContent=data.items.filter(p=>saved.has(p.id)).length;
  $('#saved').setAttribute('aria-pressed',onlySaved);
}
function render(){
  updateSaved();
  const all=filtered(), results=sorted(all.filter(p=>state.lane==='all'||lane(p)===state.lane));
  const nav=$('#lanes');nav.replaceChildren();
  for(const [k,v] of Object.entries(lanes)){
    const count=k==='all'?all.length:all.filter(p=>lane(p)===k).length;
    if(k==='tender'&&!data.items.some(p=>p.deadline)&&state.lane!==k)continue;
    const b=button(v,()=>{state.lane=k;change()});b.append(el('span','',count));b.setAttribute('aria-pressed',state.lane===k);nav.append(b);
  }
  const active=$('#active');active.replaceChildren();
  function chip(label,fn){const b=button(label,()=>{fn();change()});b.append(icon('x'));active.append(b)}
  let num=0;
  const labels={region:state.region==='unknown'?'Location unknown':state.region,source:state.source,type:({fixed:'Fixed budget',hourly:'Hourly',unknown:'No price'})[state.type],h:'Last '+state.h+' hours',budget:'Price stated',local:'Small business',all:'Include smaller projects'};
  for(const [k,v] of Object.entries(labels))if(state[k]!==defaults[k]){num++;chip(v,()=>state[k]=defaults[k])}
  if(onlySaved)chip('Saved',()=>onlySaved=false);
  $('#fnum').hidden=!num;$('#fnum').textContent=num;
  $('#count').textContent=results.length+(results.length===1?' lead':' leads');
  const list=$('#list');list.replaceChildren(...results.slice(0,size).map(card));
  $('#more').hidden=results.length<=size;
  if(!results.length){
    const empty=el('div','empty'),blank=onlySaved&&!Number($('#savedN').textContent);
    empty.append(el('h2','',blank?'No saved leads yet':'No matching leads'),el('p','',blank?'Use the bookmark on a project to keep it here.':'Try another category or widen your filters.'),button('Browse all leads',reset,'primary'));list.append(empty);
  }
}
function change(){
  size=15;
  $('#q').value=state.q;
  for(const [k,id,label] of [['cat','#category','#selectedCat'],['sort','#sort','#selectedSort']]){
    $(id).value=state[k];$(label).textContent=$(id).selectedOptions[0]?.text||state[k];
  }
  const hash=new URLSearchParams();
  for(const k in defaults)if(state[k]!==defaults[k])hash.set(k,state[k]);
  history.replaceState(null,'',location.pathname+location.search+(hash.toString()?'#'+hash:''));
  render();
}
function init(){
  const params=new URLSearchParams(location.hash.slice(1));
  for(const k in defaults)state[k]=params.get(k)||defaults[k];
  if(params.get('direct')==='1')state.lane='direct';
  if(!Object.hasOwn(lanes,state.lane))state.lane='all';
  if(![...$('#sort').options].some(o=>o.value===state.sort))state.sort='mix';
  if(![6,24,72,168,336].includes(+state.h))state.h='336';
  const cat=$('#category');cat.length=1;
  for(const c of [...new Set(data.items.flatMap(p=>p.categories))].sort())cat.add(new Option(c,c));
  if(state.cat&&![...cat.options].some(o=>o.value===state.cat))state.cat='';
  change();freshness();
}
$('#q').oninput=e=>{state.q=e.target.value;change()};
$('#category').onchange=e=>{state.cat=e.target.value;change()};
$('#sort').onchange=e=>{state.sort=e.target.value;change()};
$('#saved').onclick=()=>{
  onlySaved=!onlySaved;
  if(onlySaved){Object.assign(state,defaults);if(data.items.some(p=>saved.has(p.id)&&p.budget_usd!=null&&p.budget_usd<data.meta.min_budget))state.all='1'}
  change();
};
$('#more').onclick=()=>{size+=15;render()};
window.onhashchange=init;
document.addEventListener('keydown',e=>{
  if(e.key==='/'&&!panel.open&&document.activeElement!==$('#q')&&!e.metaKey&&!e.ctrlKey){e.preventDefault();$('#q').focus()}
});
function freshness(){
  const last=data.meta.last_success?new Date(data.meta.last_success*1000).toISOString():data.meta.generated;
  const stale=Date.now()-Date.parse(last)>35*60000||!data.meta.healthy;
  $('#health').classList.toggle('off',stale);
  $('#fresh').textContent='Updated '+ago(last);
  $('#health').title='Source status · '+dateTime(last);
  $('#notice').hidden=!stale;
  $('#notice').textContent=stale?'Updates are delayed. Showing the last available leads.':'';
  document.querySelectorAll('[data-time]').forEach(n=>n.textContent=ago(n.dataset.time));
}
let checking=false, lastCheck=0;
async function refresh(){
  freshness();
  if(document.hidden||checking||Date.now()-lastCheck<30000||location.protocol==='file:')return;
  checking=true;lastCheck=Date.now();
  try{
    const r=await fetch('feed.json?t='+Math.floor(lastCheck/60000),{cache:'no-store',signal:AbortSignal.timeout(15000)});
    if(!r.ok)return;
    const next=await r.json();
    if(Array.isArray(next.items)&&Date.parse(next.meta.generated)>Date.parse(data.meta.generated)){
      Object.assign(data,next);const oldSize=size;init();size=oldSize;render();
    }
  }catch{ /* The embedded feed remains usable offline. */ }
  finally{checking=false}
}
init();setInterval(refresh,60000);document.addEventListener('visibilitychange',refresh);window.addEventListener('focus',refresh);
if(Date.now()-Date.parse(data.meta.generated)>900000)refresh();
