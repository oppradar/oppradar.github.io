'use strict';
// Radar by Switchyard. Everything here runs in the visitor's browser; nothing is sent anywhere.
const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)];
window.radar={data};
const reduceMotion=matchMedia('(prefers-reduced-motion: reduce)').matches;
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
function button(label,fn,cls='',ico=''){
  const b=el('button',cls); b.type='button';
  if(ico)b.append(icon(ico));
  if(label)b.append(label);
  b.onclick=fn; return b;
}
function link(label,url,cls='',ico=''){
  const a=el('a',cls);
  if(ico)a.append(icon(ico));
  a.append(label);
  if(/^https?:\/\//i.test(url))a.href=url;
  a.target='_blank'; a.rel='noopener noreferrer nofollow'; return a;
}
function raw(k,d){try{return localStorage.getItem(k)??d}catch{return d}}
const store={
  get(k,d){try{const v=localStorage.getItem(k);return v==null?d:JSON.parse(v)}catch{return d}},
  set(k,v){try{localStorage.setItem(k,JSON.stringify(v));return true}catch{toast('Changes will last for this visit only.');return false}}
};

// ---------- Toasts ----------
let toastTimer;
function toast(message,action,fn){
  const n=$('#toast'),host=$('dialog[open]')||document.body;host.append(n);
  n.replaceChildren(el('span','',message));
  if(action)n.append(button(action,()=>{n.hidden=true;fn()},'undo'));
  n.hidden=false;n.classList.remove('in');void n.offsetWidth;n.classList.add('in');
  clearTimeout(toastTimer);toastTimer=setTimeout(()=>n.hidden=true,action?5200:2600);
}

// ---------- Theme ----------
function theme(dark){
  document.documentElement.classList.toggle('dark',dark);
  $('#theme').replaceChildren(icon(dark?'sun':'moon'));
  $('#theme').ariaLabel='Use '+(dark?'light':'dark')+' mode';
  document.querySelector('meta[name=theme-color]').content=dark?'#0b1621':'#102B41';
}
theme(raw('radar.theme','light')==='dark');
$('#theme').onclick=()=>{
  const dark=!document.documentElement.classList.contains('dark');theme(dark);
  try{localStorage.setItem('radar.theme',dark?'dark':'light')}catch{}
  dispatchEvent(new Event('radar:theme'));
};

// ---------- Private pipeline, kept in this browser ----------
const STAGES={saved:['Saved','save'],contacted:['Contacted','send'],won:['Won','star'],passed:['Not for me','hide']};
let pipe=store.get('radar.pipeline',{});
if(typeof pipe!=='object'||!pipe||Array.isArray(pipe))pipe={};
for(const id of store.get('radar.saved',[]))if(!pipe[id])pipe[id]={stage:'saved',at:Date.now()};
let byId=new Map();
function snap(p){return {title:p.title,url:p.url,source:p.source,amounts:p.amounts.slice(0,1),countries:p.countries,published:p.published,categories:p.categories,marketplace:p.marketplace,deadline:p.deadline||null,summary:p.summary||''}}
function persist(){
  store.set('radar.pipeline',pipe);
  store.set('radar.saved',Object.keys(pipe).filter(id=>pipe[id].stage!=='passed'));
}
function stageOf(p){return pipe[p.id]?.stage||''}
function setStage(p,stage,quiet=false){
  const before=pipe[p.id]?{...pipe[p.id]}:null;
  if(!stage)delete pipe[p.id];
  else pipe[p.id]={...(pipe[p.id]||{}),stage,at:Date.now(),snap:snap(p)};
  persist();updateCounts();
  if(!quiet){
    const undo=()=>{if(before)pipe[p.id]=before;else delete pipe[p.id];persist();render();refreshDrawer()};
    toast(stage==='passed'?'Hidden from your feed':stage==='saved'?'Saved to your pipeline':stage?'Moved to '+STAGES[stage][0]:'Removed from pipeline','Undo',undo);
  }
}
let viewed=new Set(store.get('radar.viewed',[]));
function markViewed(id){
  if(viewed.has(id))return;
  viewed.add(id);
  const list=[...viewed];store.set('radar.viewed',list.slice(-3000));
}
let agency=store.get('radar.agency',{});

// "New" means published since your previous visit. Reloads within 30 minutes keep the same baseline.
let visit=store.get('radar.visit',{});
{
  const now=Date.now();
  if(!visit.at||now-visit.at>30*60000)visit={base:visit.at||0,at:now};else visit.at=now;
  store.set('radar.visit',visit);
}
const baseline=visit.base||0;
document.addEventListener('visibilitychange',()=>{if(document.hidden){visit.at=Date.now();store.set('radar.visit',visit)}});
const isNew=p=>baseline>0&&Date.parse(p.published)>baseline;

// ---------- Lead helpers ----------
const lanes={all:'All',switchyard:'Posted on Switchyard',direct:'Direct',market:'Marketplaces',tender:'Tenders',opened:'New businesses'};
const lane=p=>p.posted?'switchyard':p.deadline?'tender':p.marketplace?'market':'direct';
// Projects businesses posted on Switchyard. Agencies reply by email; Switchyard forwards the first few.
const post=data.meta.post||null;
function respond(p,body=''){
  const relay=(data.meta.post||{}).relay;if(!p.posted||!relay)return '';
  return 'mailto:'+relay+'?subject='+encodeURIComponent('Radar lead '+p.posted.ref+(agency.name?' · '+agency.name:''))+(body?'&body='+encodeURIComponent(body):'');
}
const type=p=>!p.amounts.length?'unknown':p.amounts.some(s=>/\/hr|\/hour|per hour/i.test(s))?'hourly':'fixed';
// Each lead sits in one section: the first of its categories (chosen from the headline by rank.py).
const categories={
  'Websites':['web','Websites'],
  'Online stores':['cart','Online stores'],
  'Chatbots & voice agents':['voice','Chatbots & voice'],
  'Workflow automation':['flow','Automation'],
  'CRM & sales':['crm','CRM & sales'],
  'AI agents & integrations':['ai','AI & integrations'],
  'Apps & software':['app','Apps & software'],
  'Lead gen & scraping':['scrape','Lead gen'],
  'Documents & data':['data','Documents & data']
};
const section=p=>p.categories[0]||'';
const HT='High ticket';  // every lead with a budget of about $1,000 or more, across all sections
function mainCategory(p){
  return categories[section(p)]||['leads',section(p)||'Project'];
}
function ago(t){
  const m=Math.max(0,Math.floor((Date.now()-Date.parse(t))/60000));
  return m<1?'just now':m<60?m+' min ago':m<1440?Math.floor(m/60)+' hr ago':Math.floor(m/1440)+'d ago';
}
const dateTime=t=>new Date(t).toLocaleString('en-GB',{dateStyle:'medium',timeStyle:'short'});
const cleanTitle=t=>t.replace(/^\[hiring\]\s*/i,'').replace(/\s+--\s+\d+$/,'').replace(/\s+[–—]\s+Phase 1 Fixed Price.*$/i,'')||t;
const money=s=>s.replace(/\b\d{4,}\b/g,m=>Number(m).toLocaleString('en-GB')).replace(/\s*[-–]\s*/g,' – ').replace(/[,.;]$/,'').replace(/\/hr$/,'');
const plain=t=>t.replace(/^…\s*/,'').replace(/[#*_`>|]+/g,' ').replace(/\s+/g,' ').trim();
const live=p=>p.deadline&&!Number.isNaN(Date.parse(p.deadline))?Date.parse(p.deadline)>Date.now():Date.now()-Date.parse(p.published)<=data.meta.window_days*86400000;

function meta(p){
  const n=el('div','meta');
  if(isNew(p))n.append(el('span','new','New'));
  if(p.posted)n.append(el('span','sy','Posted on Switchyard'));
  else{
    if(lane(p)!=='market')n.append(el('span','direct',lane(p)==='direct'?'Direct':'Tender'));
    const source=el('span','src');
    if(p.source==='FreeTender')source.append(link('Data: FreeTender (freetender.net)',p.url));
    else if(p.source==='TED')source.append(link('Data: TED (ted.europa.eu), shortened','https://ted.europa.eu/'));
    else if(p.source==='CanadaBuys')source.append(link('Data: CanadaBuys, Open Government Licence – Canada','https://open.canada.ca/en/open-government-licence-canada'));
    else source.textContent=p.source;
    n.append(source);
  }
  if(p.countries.length)n.append(el('span','',p.countries.join(', ')));
  const time=el('span','time',ago(p.published));time.title=dateTime(p.published);time.dataset.time=p.published;n.append(time);
  if(p.posted)n.append(el('span','activity',p.replies+' of '+p.posted.cap+' replies'));
  else if(p.replies!=null)n.append(el('span','activity',p.replies+' '+(p.marketplace?(p.replies===1?'bid':'bids'):(p.replies===1?'reply':'replies'))));
  return n;
}
function tags(p,full=false){
  const n=el('div','tags'), [,label]=mainCategory(p);
  const labels=new Set([label,...p.tools,...(full?p.categories.map(c=>categories[c]?.[1]||c):[])]);
  if(p.badges.includes('Small business'))labels.add('Small business');
  for(const s of [...labels].slice(0,full?14:4))n.append(el('span','',s));
  return n;
}
function price(p){
  if(!p.amounts.length)return el('div','price unknown','Budget not stated');
  const n=el('div','price',money(p.amounts[0]));
  if(p.high_ticket){n.classList.add('high');n.prepend(el('span','ticket','High ticket'))}
  n.append(el('small','',[p.currency,p.deadline?'Contract value':type(p)==='hourly'?'Per hour':'Project budget'].filter(Boolean).join(' ')));
  return n;
}
function saveButton(p,full=false){
  const b=button('',e=>{
    e.stopPropagation();
    const on=stageOf(p)&&stageOf(p)!=='passed';
    setStage(p,on?'':'saved');sync();render();refreshDrawer();
  },'bookmark');
  function sync(){
    const st=stageOf(p),on=st&&st!=='passed';
    b.setAttribute('aria-pressed',!!on);
    b.title=on?'In your pipeline: '+STAGES[st][0]:'Save to pipeline';
    b.setAttribute('aria-label',b.title+' · '+p.title);
    b.replaceChildren(icon(on&&st!=='saved'?STAGES[st][1]:'save'));if(full)b.append(on?STAGES[st][0]:'Save');
  }
  sync();return b;
}

// ---------- Cards ----------
function card(p,i){
  const art=el('article','lead'),[style]=mainCategory(p),tile=el('div','tile '+style);
  art.dataset.id=p.id;art.style.setProperty('--i',Math.min(i,14));
  if(viewed.has(p.id))art.classList.add('seen');
  const st=stageOf(p);if(st)art.dataset.stage=st;
  tile.append(icon(style==='leads'?'search':style));
  const copy=el('div','copy'),title=el('h2');
  title.append(button(cleanTitle(p.title),()=>detail(p),'open'));
  const line=data.meta.summaries!==false&&p.summary?p.summary:plain(p.excerpt).slice(0,190);
  const snippet=el('p','snippet',line);
  copy.append(meta(p),title,snippet,tags(p));
  const acts=el('div','acts');
  acts.append(saveButton(p),button('',e=>{e.stopPropagation();setStage(p,stageOf(p)==='passed'?'':'passed');render()},'quick','hide'));
  acts.lastChild.title=acts.lastChild.ariaLabel='Not for me · '+p.title;
  const out=p.posted?link('',p.url,'quick','send'):link('',p.url,'quick','ext');
  if(p.posted){out.removeAttribute('target');out.href=respond(p)||'#';out.title=out.ariaLabel='Reply through Switchyard · '+p.title;out.onclick=e=>{e.stopPropagation();markViewed(p.id);if(!respond(p)){e.preventDefault();detail(p)}}}
  else{out.title=out.ariaLabel='View original · '+p.title;out.onclick=e=>{e.stopPropagation();markViewed(p.id)}}
  acts.append(out);
  if(p.posted)art.classList.add('posted');
  art.append(tile,copy,price(p),acts);
  art.onclick=e=>{if(!e.target.closest('button,a')&&!window.getSelection().toString())detail(p)};
  art.onpointerenter=()=>dispatchEvent(new CustomEvent('radar:focus',{detail:p.id}));
  return art;
}

// ---------- Dialogs ----------
const panel=$('#panel'), contents=$('#contents'), drawer=$('#drawer');
function show(title,...nodes){
  $('#panelTitle').textContent=title;contents.replaceChildren(...nodes);
  if(drawer.open)drawer.close();
  if(!panel.open)panel.showModal();panel.scrollTop=0;panel.querySelector('.close').focus();
}
panel.querySelector('.close').onclick=()=>panel.close();
for(const d of [panel,drawer])d.addEventListener('click',e=>{
  const r=d.getBoundingClientRect();
  if(e.target===d&&(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom))d.close();
});

// ---------- Opener template (plain text, no AI) ----------
const PITCH={
  web:'We design and build fast, mobile-friendly websites that turn visitors into enquiries.',
  cart:'We build and fix online stores on Shopify and WooCommerce, from product pages to checkout.',
  app:'We build web and mobile apps, from a first version to adding features to existing software.',
  voice:'We set up AI receptionists and chatbots that answer calls and messages around the clock, book appointments and hand over to your team.',
  flow:'We automate repetitive admin with tools like n8n, Make and Zapier, so work moves between your apps without copy and paste.',
  crm:'We set up and connect CRMs such as HubSpot and GoHighLevel, so every lead is captured, followed up and tracked.',
  ai:'We build AI agents and integrations that plug into the tools you already use.',
  scrape:'We build lead generation and data collection workflows that deliver clean, usable contacts.',
  data:'We automate document and data work, from extraction to spreadsheets and reporting.',
  leads:'We build websites, automations and AI tools for growing businesses.'
};
function opener(p){
  const [style]=mainCategory(p),t=cleanTitle(p.title).replace(/[.!?]+$/,'');
  const lines=['Hi there,',''];
  lines.push((p.posted?`I saw your project on Switchyard (${p.posted.ref}).`:`I saw your post about “${t}”${p.source&&!p.marketplace?' on '+p.source:''}.`)+(agency.name?` I run ${agency.name}.`:''));
  lines.push(agency.pitch||PITCH[style]||PITCH.leads);
  lines.push('');
  const tools=p.tools.slice(0,3);
  lines.push((tools.length?`We work with ${tools.join(tools.length>2?', ':' and ').replace(/, ([^,]*)$/,' and $1')} regularly. `:'')+
    `I'd be happy to send a short plan, timeline and fixed quote${p.amounts.length&&type(p)!=='hourly'?' that fits your budget':''}.`);
  if(agency.link)lines.push('','Recent work: '+agency.link);
  lines.push('','Best,',agency.sign||agency.name||'');
  return lines.join('\n').trim();
}

// ---------- Lead drawer ----------
let current=[], open=null;
function refreshDrawer(){if(drawer.open&&open)detail(open,true)}
function detail(p,keep=false){
  open=p;markViewed(p.id);
  const box=$('#lead'),wrap=el('div','leadBody');
  const head=el('div','leadHead');head.append(meta(p));
  const h=el('h3','brief',cleanTitle(p.title));h.id='leadTitle';
  const cost=el('div','details');cost.append(price(p));
  if(p.budget_usd!=null&&p.currency&&p.currency!=='USD')cost.append(el('span','approx','≈ US$'+p.budget_usd.toLocaleString('en-GB')+' upper end'));
  const stages=el('div','stages');stages.setAttribute('role','group');stages.ariaLabel='Pipeline stage';
  for(const [k,[label,ic]] of Object.entries(STAGES)){
    const b=button(label,()=>{setStage(p,stageOf(p)===k?'':k);render();refreshDrawer()},'stage',ic);
    b.setAttribute('aria-pressed',stageOf(p)===k);stages.append(b);
  }
  const brief=el('div','briefText');
  brief.append(el('h4','',p.posted?'From the business':p.source==='FreeTender'?'Tender summary':'From the listing'),el('p','',p.excerpt.replace(/(^|\s)[#*_`>]+(?=\s|$)/g,'$1').replace(/\*\*/g,'')));
  if(p.posted?.timescale)brief.append(el('p','when','When: '+p.posted.timescale));
  const tg=tags(p,true);
  const warn=el('div','cautions');
  if(p.deadline)warn.append(el('p','','Tender closes '+dateTime(p.deadline)+'. Check eligibility in the notice.'));
  for(const c of p.cautions)warn.append(el('p','',c));
  const draft=el('div','draft'),ta=el('textarea');
  ta.value=opener(p);ta.rows=9;ta.setAttribute('aria-label','Opener message');ta.spellcheck=true;
  const dh=el('div','draftHead');dh.append(el('h4','','Your opener'),button('Edit your details',agencyForm,'plain small','pen'));
  const da=el('div','draftActs');
  da.append(button('Copy opener',async()=>{try{await navigator.clipboard.writeText(ta.value);toast('Opener copied. Paste it into the original listing.')}catch{ta.select();toast('Press Ctrl or Cmd + C to copy')}},'ghost','copy'));
  draft.append(dh,ta,da);
  if(p.posted)draft.append(el('p','hint','Switchyard forwards the first '+p.posted.cap+' replies to the business. Include your website and how to reach you.'));
  if(!agency.name&&!agency.pitch)draft.append(el('p','hint','Add your agency details once to personalise every opener.'));
  const notes=el('div','notes'),nt=el('textarea');
  nt.rows=3;nt.placeholder='Private notes, e.g. called Tuesday, follow up Friday';nt.value=pipe[p.id]?.note||'';nt.setAttribute('aria-label','Private notes');
  nt.oninput=()=>{
    if(!pipe[p.id])pipe[p.id]={stage:'saved',at:Date.now(),snap:snap(p)};
    pipe[p.id].note=nt.value.slice(0,2000);persist();updateCounts();
  };
  notes.append(el('h4','','Notes'),nt);
  const actions=el('div','actions sticky');
  let view;
  if(p.posted){
    view=link('Reply through Switchyard','','primary','send');view.removeAttribute('target');view.href=respond(p)||'#';
    view.onclick=e=>{markViewed(p.id);const to=respond(p,ta.value);if(to)view.href=to;else{e.preventDefault();toast('Replies open soon.')}};
  }else{view=link(p.source==='FreeTender'?'View notice':'View original',p.url,'primary','ext');view.onclick=()=>markViewed(p.id)}
  actions.append(button('',async()=>{
    const url=p.url;
    if(navigator.share){try{await navigator.share({title:cleanTitle(p.title),url});return}catch(e){if(e.name==='AbortError')return}}
    try{await navigator.clipboard.writeText(url);toast(p.posted?'Link copied':'Original link copied')}catch{window.prompt('Copy the link',url)}
  },'ghost square','share'),saveButton(p,true),view);
  actions.children[0].title=actions.children[0].ariaLabel='Share or copy link';
  wrap.append(head,h,cost,stages,brief,tg);
  if(warn.childElementCount)wrap.append(warn);
  // Formal tenders have their own submission routes.
  if(!p.deadline)wrap.append(draft);
  wrap.append(notes);
  box.replaceChildren(wrap,actions);
  const i=current.findIndex(x=>x.id===p.id);
  $('#leadPos').textContent=i>=0?(i+1)+' of '+current.length:'';
  $('#prevLead').disabled=i<=0;$('#nextLead').disabled=i<0||i>=current.length-1;
  if(panel.open)panel.close();
  if(!drawer.open){drawer.showModal();}
  if(!keep){box.scrollTop=0;drawer.querySelector('#closeLead').focus()}
  const node=document.querySelector(`article[data-id="${CSS.escape(p.id)}"]`);if(node)node.classList.add('seen');
}
function step(d){
  const i=current.findIndex(x=>x.id===open?.id),n=current[i+d];
  if(n){detail(n);const node=document.querySelector(`article[data-id="${CSS.escape(n.id)}"]`);node?.scrollIntoView({block:'nearest'})}
}
$('#prevLead').onclick=()=>step(-1);$('#nextLead').onclick=()=>step(1);$('#closeLead').onclick=()=>drawer.close();
drawer.addEventListener('close',()=>{const n=open&&document.querySelector(`article[data-id="${CSS.escape(open.id)}"] .open`);if(n)n.focus({preventScroll:true});open=null;render()});

function agencyForm(){
  const f=$('#agencyForm').content.querySelector('form').cloneNode(true);
  for(const k of ['name','sign','pitch','link'])f.elements[k].value=agency[k]||'';
  f.querySelector('.clear').onclick=()=>{agency={};store.set('radar.agency',agency);panel.close();toast('Agency details cleared')};
  f.onsubmit=e=>{
    e.preventDefault();
    const link=f.elements.link.value.trim();
    agency={name:f.elements.name.value.trim(),sign:f.elements.sign.value.trim(),pitch:f.elements.pitch.value.trim(),link:/^https?:\/\//i.test(link)?link:''};
    store.set('radar.agency',agency);panel.close();toast('Saved. Your openers are now personalised.');
  };
  show('Your agency',f);
}
$('#agencyBtn').onclick=agencyForm;

function sources(){
  const intro=el('p','lede','Feed published '+dateTime(data.meta.generated)+'. Checks run every 15 minutes, and some sources wait longer between checks. A successful check can still find no matching requests.');
  const rows=el('div','sourceList');
  for(const s of [...data.meta.sources].sort((a,b)=>a.name.localeCompare(b.name))){
    const row=el('div','sourceLine'),n=data.items.filter(i=>i.source===s.name).length,state=s.ok===s.total?'ok':s.ok?'part':'off';
    const name=el('span','sname');name.append(el('i','dot '+state),s.name);
    row.append(name,el('span','scount',n+(n===1?' lead':' leads')),el('span','swhen',(state==='ok'?'Checked':state==='part'?'Partly checked':s.limited?'Rate limited':'Unavailable')+(s.checked?' '+ago(new Date(s.checked*1000).toISOString()):'')));
    rows.append(row);
  }
  const note=el('p','hint','Counts include smaller projects. Contains public sector information licensed under the ');
  note.append(link('Open Government Licence v3.0','https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/'),'.');
  note.append(' Additional public notices come from ',link('FreeTender','https://freetender.net/'),'. Check the buyer’s original deadline and eligibility criteria.');
  show('Source status',intro,rows,note);
}
function shortcuts(){show('Keyboard shortcuts',$('.keys dl').cloneNode(true))}
function fillPost(node){
  for(const n of node.querySelectorAll('.cap'))n.textContent=post.cap;
  for(const a of node.querySelectorAll('.relay')){a.textContent=post.relay;a.href='mailto:'+post.relay}
  const form=node.querySelector('.postForm');if(form)form.href=post.form;
  return node;
}
function privacy(){if(post)show('Privacy notice',fillPost($('#privacyInfo').content.cloneNode(true)))}
function postProject(){
  if(!post)return;
  show('Post a project',fillPost($('#postInfo').content.cloneNode(true)));
  contents.querySelector('.viewPrivacy').onclick=privacy;
}
if(post){
  for(const id of ['#postBtn','#postLink','#postBand','#privacyBtn'])$(id).hidden=false;
  $('#postBtn').onclick=postProject;$('#privacyBtn').onclick=privacy;
}
$('#health').onclick=$('#sources').onclick=sources;
$('#about').onclick=$('#aboutFooter').onclick=()=>{
  show('How Radar works',$('#explain').content.cloneNode(true));
  contents.querySelector('.viewSources').onclick=sources;contents.querySelector('.viewKeys').onclick=shortcuts;
};

// ---------- State, filters and URL ----------
const defaults={q:'',cat:'',lane:'all',sort:'mix',source:'',region:'',type:'',h:'336',budget:'',local:'',all:'',fresh:'',hidden:'',view:'',st:'saved'};
const state={...defaults};
let size=30;
function reset(){Object.assign(state,defaults);change()}
$('#filters').onclick=()=>{
  const f=$('#filterForm').content.querySelector('form').cloneNode(true);
  for(const name of [...new Set(data.items.map(p=>p.source))].sort())f.elements.source.add(new Option(name,name));
  for(const c of catList())f.elements.cat.add(new Option(c,c));
  for(const k of ['source','type','h','cat'])f.elements[k].value=state[k];
  for(const k of ['budget','local','hidden'])f.elements[k].checked=!!state[k];
  f.querySelector('.reset').onclick=()=>{panel.close();reset()};
  f.onsubmit=e=>{
    e.preventDefault();
    for(const k of ['source','type','h','cat'])state[k]=f.elements[k].value||defaults[k];
    for(const k of ['budget','local','hidden'])state[k]=f.elements[k].checked?'1':'';
    state.view='';panel.close();change();
  };
  show('Filters',f);
};
function catList(){return [...new Set(data.items.map(section).filter(Boolean))].sort((a,b)=>(Object.keys(categories).indexOf(a)+99)%99-(Object.keys(categories).indexOf(b)+99)%99||a.localeCompare(b))}
function base(p,ignore=''){
  if(!live(p))return false;
  if(stageOf(p)==='passed'&&!state.hidden)return false;
  if(Date.now()-Date.parse(p.published)>Number(state.h)*3600000)return false;
  if(state.source&&state.source!==p.source)return false;
  if(ignore!=='cat'&&state.cat&&(state.cat===HT?!p.high_ticket:section(p)!==state.cat))return false;
  if(ignore!=='region'&&state.region&&!(state.region==='unknown'?!p.countries.length:p.countries.includes(state.region)))return false;
  if(state.type&&type(p)!==state.type||state.budget&&!p.amounts.length||state.local&&!p.badges.includes('Small business'))return false;
  if(ignore!=='small'&&!state.all&&small(p))return false;
  if(ignore!=='fresh'&&state.fresh&&!isNew(p))return false;
  const words=state.q.toLowerCase().trim().split(/\s+/).filter(Boolean);
  if(!words.length)return true;
  const text=[p.title,p.summary||'',p.excerpt,p.source,...p.tools,...p.categories,...p.countries,...p.badges,p.posted?.ref||''].join(' ').toLowerCase();
  return words.every(w=>text.includes(w));
}
// A fixed budget whose top figure is under the threshold. Hourly rates and unknown budgets are never small.
const small=p=>type(p)==='fixed'&&p.budget_usd!=null&&p.budget_usd<data.meta.min_budget;
const filtered=(ignore)=>data.items.filter(p=>base(p,ignore));
function sorted(items){
  const latest=(a,b)=>Date.parse(b.published)-Date.parse(a.published);
  const comparisons={new:latest,score:(a,b)=>b.score-a.score,budget:(a,b)=>(b.budget_usd??-1)-(a.budget_usd??-1),few:(a,b)=>(a.replies??1e9)-(b.replies??1e9)};
  if(Object.hasOwn(comparisons,state.sort))return items.sort((a,b)=>comparisons[state.sort](a,b)||latest(a,b));
  // Keep the timeline moving, reserving periodic slots for other sources.
  items.sort(latest);
  // Projects posted on Switchyard come first: they are checked and nobody else has them.
  const out=items.filter(p=>p.posted),seen=new Set();items=items.filter(p=>!p.posted);
  while(items.length){
    let i=0;
    // Bring distinct sources into the first screenful and keep every match.
    // Later pages resume the gentler rotation. Explicit sorts bypass this.
    if(out.length&&(out.length<15?out.length%3===1:out.length%4===1)&&seen.has(items[0].source)){
      // Tenders are never pulled forward by this rotation: they rank like every other lead.
      i=items.findIndex(p=>!p.deadline&&!seen.has(p.source));
      if(i<0)i=items.findIndex(p=>!p.deadline&&p.source!==items[0].source&&p.source!==out.at(-1).source);
    }
    // When similar marketplace requests cluster, feature another service from the same day.
    if(i===0&&out.length>=2&&state.lane!=='direct'&&!items[0].deadline){
      const recent=out.slice(-2).map(p=>mainCategory(p)[0]);
      const top=items[0];
      if(recent.includes(mainCategory(top)[0])){
        i=items.findIndex(p=>p.source===top.source&&Date.parse(top.published)-Date.parse(p.published)<86400000&&!recent.includes(mainCategory(p)[0]));
      }
    }
    const [next]=items.splice(Math.max(0,i),1);seen.add(next.source);out.push(next);
  }
  // High-ticket leads ($1,000+) come next, keeping the same mix within each group.
  return [...out.filter(p=>p.posted),...out.filter(p=>!p.posted&&p.high_ticket),...out.filter(p=>!p.posted&&!p.high_ticket)];
}
function updateCounts(){
  const n=Object.values(pipe).filter(e=>e.stage&&e.stage!=='passed').length;
  $('#pipeN').textContent=n;$('#pipeN').hidden=!n;
  $('#pipeBtn').setAttribute('aria-pressed',state.view==='pipeline');
  $('#radarBtn').setAttribute('aria-pressed',state.view!=='pipeline');
}

// ---------- Rendering ----------
let animate=true;
function renderCats(){
  const nav=$('#cats'),pool=filtered('cat'),counts={};
  for(const p of pool){const c=section(p);if(c)counts[c]=(counts[c]||0)+1}
  const mk=(key,label,ic,n)=>{
    const b=button('',()=>{state.cat=state.cat===key?'':key;state.view='';change()},'chip');
    b.append(icon(ic),el('span','',label),el('b','',n));b.setAttribute('aria-pressed',state.cat===key);return b;
  };
  const chips=[mk('', 'All work','grid',pool.length)];
  const big=pool.filter(p=>p.high_ticket).length;
  if(big||state.cat===HT){const b=mk(HT,'High ticket $1k+','bolt',big);b.classList.add('ht');chips.push(b)}
  for(const c of catList())if(counts[c]||state.cat===c)chips.push(mk(c,categories[c]?.[1]||c,categories[c]?.[0]||'search',counts[c]||0));
  nav.replaceChildren(...chips);
}
function render(){
  updateCounts();
  document.body.classList.toggle('piping',state.view==='pipeline');
  if(state.view==='pipeline'){renderPipeline();return}
  renderCats();
  const all=filtered(), results=sorted(all.filter(p=>state.lane==='all'||lane(p)===state.lane));
  current=results;
  const nav=$('#lanes');nav.replaceChildren();
  for(const [k,v] of Object.entries(lanes)){
    const count=k==='opened'?(data.meta.signals?.count||0):k==='all'?all.length:all.filter(p=>lane(p)===k).length;
    if((k==='tender'&&!data.items.some(p=>p.deadline)||k==='switchyard'&&!data.items.some(p=>p.posted)||k==='opened'&&!data.meta.signals)&&state.lane!==k)continue;
    const b=button(v,()=>{if((k==='opened')!==(state.lane==='opened'))state.cat='';state.lane=k;change()});b.append(el('span','',laneCount(count)));b.setAttribute('aria-pressed',state.lane===k);nav.append(b);
  }
  scrollLane(nav);
  if(state.lane==='opened'){renderOpened();renderRail();return}
  const box=$('#hideSmall'),min=data.meta.min_budget;
  const hiddenSmall=state.all?0:filtered('small').filter(p=>small(p)&&(state.lane==='all'||lane(p)===state.lane)).length;
  box.hidden=!min;box.querySelector('input').checked=!state.all;
  box.querySelector('span').textContent='Hide jobs under $'+min.toLocaleString('en-US')+' ('+hiddenSmall+' hidden)';
  const fresh=filtered('fresh').filter(isNew).length;
  $('#newOnly').hidden=!fresh&&!state.fresh;$('#newN').textContent=fresh;$('#newOnly').setAttribute('aria-pressed',!!state.fresh);
  const active=$('#active');active.replaceChildren();
  function chip(label,fn){const b=button(label,()=>{fn();change()});b.append(icon('x'));active.append(b)}
  let num=0;
  const labels={source:state.source,type:({fixed:'Fixed budget',hourly:'Hourly',unknown:'No price'})[state.type],h:'Last '+state.h+' hours',budget:'Price stated',local:'Small business',hidden:'Showing hidden'};
  for(const [k,v] of Object.entries(labels))if(state[k]!==defaults[k]){num++;chip(v,()=>state[k]=defaults[k])}
  if(state.q)chip('“'+state.q+'”',()=>state.q='');
  if(state.region)chip(state.region==='unknown'?'Location not stated':state.region,()=>state.region='');
  $('#fnum').hidden=!num;$('#fnum').textContent=num;
  $('#count').textContent=results.length+(results.length===1?' lead':' leads');
  const list=$('#list');list.classList.toggle('enter',animate&&!reduceMotion);animate=false;
  list.replaceChildren(...results.slice(0,size).map(card));
  $('#more').hidden=results.length<=size;
  $('#more').textContent='Show more leads ('+(results.length-Math.min(size,results.length))+' left)';
  if(!results.length){
    const empty=el('div','empty');
    empty.append(el('h2','','No matching leads'),el('p','',state.fresh?'Nothing new since your last visit matches these filters yet.':hiddenSmall?hiddenSmall+(hiddenSmall===1?' job under $':' jobs under $')+min.toLocaleString('en-US')+' '+(hiddenSmall===1?'is':'are')+' hidden. Untick the box above to show '+(hiddenSmall===1?'it':'them')+'.':'Try another category or widen your filters.'),button('Browse all leads',reset,'primary'));list.append(empty);
  }
  renderRail();
}
// ---------- New businesses ----------
// A separate cold-call list from official open data: businesses that have just opened.
// They are not requests for work, so they never mix with leads or their counts.
// Chicago's terms require this sentence, unchanged, wherever Chicago rows are shown.
const CHICAGO_DISCLAIMER='This site provides applications using data that has been modified for use from its original source, www.cityofchicago.org, the official website of the City of Chicago. The City of Chicago makes no claims as to the content, accuracy, timeliness, or completeness of any of the data provided at this site. The data provided at this site is subject to change at any time. It is understood that the data provided at this site is being used at one’s own risk.';
const chicagoAllowed=meta=>!!meta&&meta.chicago_disclaimer===CHICAGO_DISCLAIMER;
let opened=null,openedLoading=false,openedStamp='';
// Full figures on a wide screen. A five-digit count is shortened only where the tab row is narrow.
function laneCount(n){
  if(matchMedia('(max-width:480px)').matches&&n>=1000){
    const k=Math.round(n/100)/10;
    return (k>=10?String(Math.round(k)):String(k))+'k';
  }
  return n.toLocaleString('en-GB');
}
function scrollLane(nav){
  const on=nav.querySelector('[aria-pressed=true]');
  if(!on||nav.scrollWidth<=nav.clientWidth)return;
  const left=on.offsetLeft,right=left+on.offsetWidth,view=nav.clientWidth;
  if(left<nav.scrollLeft)nav.scrollLeft=Math.max(0,left-8);
  else if(right>nav.scrollLeft+view)nav.scrollLeft=right-view+8;
}
async function loadOpened(){
  if(opened||openedLoading)return;openedLoading=true;
  try{
    const r=await fetch('signals.json?t='+Date.parse(data.meta.generated),{signal:AbortSignal.timeout(20000)});
    if(r.ok){
      // Compact rows: n name, t type, p place, c country, s source, d opened, u own link, x detail.
      const raw=await r.json(),src=raw.meta.sources||[],types=raw.meta.types||{};
      opened={meta:raw.meta,items:raw.items.map(r=>({name:r.n,type:r.t,place:r.p,country:r.c,source:src[r.s]?.name||'',started:r.d||'',
        url:r.u||src[r.s]?.url||'',detail:r.x||'',pitch:types[r.t]||'',key:(r.n+' '+r.t+' '+r.p+' '+(r.x||'')).toLowerCase()}))};
    }
  }catch{ /* shown as unavailable below */ }
  openedLoading=false;opened=opened||{meta:{sources:[]},items:[]};
  if(state.lane==='opened')render();
}
function openedCard(b,i){
  const art=el('article','lead opened'),tile=el('div','tile web');
  art.style.setProperty('--i',Math.min(i,14));tile.append(icon('pin'));
  const copy=el('div','copy'),m=el('div','meta');
  m.append(el('span','direct','New business'),el('span','src',b.source),el('span','',b.place));
  if(b.started){const t=el('span','time','opened '+new Date(b.started+'T12:00:00Z').toLocaleDateString('en-GB',{day:'numeric',month:'short'}));m.append(t)}
  else m.append(el('span','time','awaiting first inspection'));
  const title=el('h2');title.append(link(b.name,b.url,'open'));
  const tg=el('div','tags');for(const t of [b.type,b.detail].filter(Boolean))tg.append(el('span','',t));
  copy.append(m,title,el('p','snippet','Pitch: '+b.pitch),tg);
  const acts=el('div','acts');
  const find=link('','https://www.google.com/maps/search/?api=1&query='+encodeURIComponent(b.name+' '+b.place),'quick','search');
  find.title=find.ariaLabel='Find phone number and website · '+b.name;
  const rec=link('',b.url,'quick','ext');rec.title=rec.ariaLabel='Official record · '+b.name;
  acts.append(find,rec);art.append(tile,copy,el('div','price unknown',b.country),acts);
  return art;
}
function renderOpened(){
  $('#hideSmall').hidden=true;$('#newOnly').hidden=true;$('#active').replaceChildren();
  const list=$('#list');
  if(!opened){$('#cats').replaceChildren();loadOpened();$('#count').textContent='Loading new businesses…';list.replaceChildren();$('#more').hidden=true;openedStamp='';return}
  const q=(state.q||'').toLowerCase();
  // Alternate sources so both countries show on the first screen.
  const shown=(opened.items||[]).filter(b=>b.source!=='Chicago Data Portal'||chicagoAllowed(opened.meta));
  const groups={};for(const b of shown)(groups[b.source]=groups[b.source]||[]).push(b);
  const mixed=[],lists=Object.values(groups);
  for(let i=0;lists.some(g=>i<g.length);i++)for(const g of lists)if(i<g.length)mixed.push(g[i]);
  const pool=mixed.filter(b=>(!state.region||b.country===state.region)&&(!q||b.key.includes(q)));
  // Chips by kind of business, so a caller can work one trade at a time. state.cat holds the chosen kind.
  const counts={};for(const b of pool)counts[b.type]=(counts[b.type]||0)+1;
  const rows=state.cat?pool.filter(b=>b.type===state.cat):pool;
  $('#count').textContent=rows.length.toLocaleString('en-GB')+' new businesses';
  $('#more').hidden=rows.length<=size;
  $('#more').textContent='Show more ('+(rows.length-Math.min(size,rows.length)).toLocaleString('en-GB')+' left)';
  // Show more keeps the cards already drawn and appends the next batch. A new chip or filter still starts over.
  const stamp=[q,state.region||'',state.cat||'',opened.meta.generated||''].join('\0');
  const drawn=stamp===openedStamp?list.querySelectorAll('article.lead').length:0;
  if(drawn&&drawn<size){
    list.append(...rows.slice(drawn,size).map((b,i)=>openedCard(b,drawn+i)));
    return;
  }
  const kinds=Object.keys(counts).sort((a,b)=>counts[b]-counts[a]);
  if(state.cat&&!counts[state.cat])kinds.push(state.cat);
  const chip=(key,label,n)=>{const c=button('',()=>{state.cat=state.cat===key?'':key;change()},'chip');c.append(icon(key?'pin':'grid'),el('span','',label),el('b','',n.toLocaleString('en-GB')));c.setAttribute('aria-pressed',state.cat===key);return c};
  $('#cats').replaceChildren(chip('','All kinds',pool.length),...kinds.slice(0,24).map(k=>chip(k,k,counts[k]||0)));
  const head=el('div','openedHead');
  const note=el('p','','Businesses that opened in the last '+(opened.meta.window_days||14)+' days, from official records. These are not job requests: they are people to call with an offer. Search the name to find their number.');
  const credits=el('p','');credits.append('Data: ');
  (opened.meta.sources||[]).forEach((s,i)=>{if(i)credits.append(' · ');credits.append(link(s.credit,s.licence))});
  head.append(note);if(opened.meta.sources?.length)head.append(credits);
  if(chicagoAllowed(opened.meta))head.append(el('p','disclaimer',CHICAGO_DISCLAIMER));
  list.replaceChildren(head,...rows.slice(0,size).map(openedCard));
  if(!rows.length)list.append(el('div','empty',shown.length?'No new businesses match these filters.':'New businesses are not available right now.'));
  openedStamp=stamp;
}
function pipeEntries(){
  return Object.entries(pipe).map(([id,e])=>({id,...e,p:byId.get(id),s:byId.get(id)?snap(byId.get(id)):e.snap})).filter(e=>e.s&&e.stage);
}
function renderPipeline(){
  $('#cats').replaceChildren();$('#active').replaceChildren();$('#hideSmall').hidden=true;$('#more').hidden=true;$('#newOnly').hidden=true;
  const entries=pipeEntries(),nav=$('#lanes');nav.replaceChildren();
  for(const [k,[label]] of Object.entries(STAGES)){
    const b=button(label,()=>{state.st=k;change()});b.append(el('span','',entries.filter(e=>e.stage===k).length));b.setAttribute('aria-pressed',state.st===k);nav.append(b);
  }
  const rows=entries.filter(e=>e.stage===state.st).sort((a,b)=>b.at-a.at);
  current=rows.map(e=>e.p).filter(Boolean);
  const list=$('#list'),head=el('div','pipeHead');
  head.append(el('p','',state.st==='passed'?'Leads you marked “Not for me” are hidden from the feed.':'Your pipeline stays in this browser. Saved leads stay here after they leave the feed.'));
  const acts=el('div','');
  acts.append(button('Export CSV',exportCsv,'ghost','down2'));
  head.append(acts);
  const items=rows.map(e=>pipeCard(e));
  if(!items.length){
    const empty=el('div','empty');
    empty.append(el('h2','',state.st==='saved'?'No saved leads yet':'Nothing here yet'),el('p','',state.st==='saved'?'Use the bookmark on any lead, or press S, to keep it here.':'Move leads here from the lead panel as you work them.'),button('Browse leads',goHome,'primary'));
    items.push(empty);
  }
  list.classList.remove('enter');list.replaceChildren(head,...items);
  $('#count').textContent=rows.length+' in '+STAGES[state.st][0];
  renderRail();
}
function pipeCard(e){
  const s=e.s,art=el('article','lead pipe'),copy=el('div','copy'),info=el('div','meta');
  art.dataset.stage=e.stage;art.dataset.id=e.id;
  if(!e.p)info.append(el('span','gone','Left the feed'));
  info.append(el('span','src',s.source));
  if(s.countries?.length)info.append(el('span','',s.countries.join(', ')));
  info.append(el('span','','Updated '+ago(new Date(e.at).toISOString())));
  const h=el('h2');h.append(e.p?button(cleanTitle(s.title),()=>detail(e.p),'open'):link(cleanTitle(s.title),s.url,'open'));
  copy.append(info,h);
  if(data.meta.summaries!==false&&s.summary)copy.append(el('p','snippet',s.summary));
  if(e.note)copy.append(el('p','snippet note',e.note));
  const right=el('div','pipeSide'),sel=el('select');sel.ariaLabel='Stage';
  for(const [k,[label]] of Object.entries(STAGES))sel.add(new Option(label,k,false,k===e.stage));
  sel.add(new Option('Remove',''));
  sel.onchange=()=>{const p=e.p||{id:e.id,...s,tools:[],badges:[],amounts:s.amounts||[]};if(sel.value){pipe[e.id]={...pipe[e.id],stage:sel.value,at:Date.now()};persist();updateCounts();toast('Moved to '+STAGES[sel.value][0])}else setStage(p,'');render()};
  right.append(el('div','price'+(s.amounts?.length?'':' unknown'),s.amounts?.length?money(s.amounts[0]):'No budget'),sel);
  const tile=el('div','tile stage-'+e.stage);tile.append(icon(STAGES[e.stage][1]));
  art.append(tile,copy,right);
  return art;
}
function exportCsv(){
  const q=v=>'"'+String(v??'').replace(/"/g,'""')+'"';
  const rows=[['Stage','Title','Source','Budget','Location','Posted','Link','Notes','Updated']];
  for(const e of pipeEntries())rows.push([STAGES[e.stage][0],e.s.title,e.s.source,(e.s.amounts||[])[0]||'',(e.s.countries||[]).join(' '),e.s.published,e.s.url,e.note||'',new Date(e.at).toISOString()]);
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob(['﻿'+rows.map(r=>r.map(q).join(',')).join('\r\n')],{type:'text/csv'}));
  a.download='switchyard-pipeline.csv';document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(a.href),4000);toast('Pipeline exported');
}

// ---------- Rail: live stats ----------
function countUp(node,to,fmt=n=>n.toLocaleString('en-GB')){
  const from=Number(node.dataset.v||0);node.dataset.v=to;
  if(reduceMotion||from===to){node.textContent=fmt(to);return}
  const t0=performance.now();
  const tick=t=>{const k=Math.min(1,(t-t0)/700),e=1-Math.pow(1-k,3);node.textContent=fmt(Math.round(from+(to-from)*e));if(k<1)requestAnimationFrame(tick)};
  requestAnimationFrame(tick);
}
let railBuilt=false;
function renderRail(){
  const items=data.items.filter(live),day=items.filter(p=>Date.now()-Date.parse(p.published)<86400000);
  const budgets=items.map(p=>type(p)==='fixed'&&!p.deadline?p.budget_usd:null).filter(v=>v!=null&&v>0).sort((a,b)=>a-b);
  const median=budgets.length?Math.round((budgets[Math.floor((budgets.length-1)/2)]+budgets[Math.floor(budgets.length/2)])/2):0;
  const okSources=data.meta.sources.filter(s=>s.ok>0).length;
  const nums=$('#nums');
  const stats=[['day','New in 24 hours',day.length],['direct','Direct requests',items.filter(p=>lane(p)==='direct').length],['median','Median budget',median,n=>n?'$'+n.toLocaleString('en-GB'):'–'],['src','Sources responding',okSources,n=>n+'/'+data.meta.sources.length]];
  if(!railBuilt){nums.replaceChildren(...stats.map(([k,label])=>{const d=el('div','num');d.dataset.k=k;d.append(el('b','','0'),el('span','',label));return d}))}
  for(const [k,,v,fmt] of stats)countUp(nums.querySelector(`[data-k="${k}"] b`),v,fmt);
  // Categories
  const counts={};for(const p of items){const c=section(p);if(c)counts[c]=(counts[c]||0)+1}
  const top=Object.entries(counts).sort((a,b)=>b[1]-a[1]).slice(0,7),max=Math.max(1,...top.map(x=>x[1]));
  $('#bars').replaceChildren(...top.map(([c,n])=>{
    const b=button('',()=>{state.cat=c;state.view='';change();scrollToList()},'barRow');
    const bar=el('i');bar.style.setProperty('--w',(n/max*100).toFixed(1)+'%');
    b.append(el('span','',categories[c]?.[1]||c),el('b','',n),bar);b.setAttribute('aria-pressed',state.cat===c);return b;
  }));
  // Markets
  const mk={};for(const p of items)for(const c of p.countries)mk[c]=(mk[c]||0)+1;
  const mt=Object.entries(mk).sort((a,b)=>b[1]-a[1]),mmax=Math.max(1,...mt.map(x=>x[1]));
  $('#markets').replaceChildren(...mt.map(([c,n])=>{
    const b=button('',()=>{state.region=state.region===c?'':c;state.view='';change();scrollToList()},'barRow');
    const bar=el('i');bar.style.setProperty('--w',(n/mmax*100).toFixed(1)+'%');
    b.append(el('span','',c),el('b','',n),bar);b.setAttribute('aria-pressed',state.region===c);return b;
  }));
  // Tools
  const tc={};for(const p of items)for(const t of p.tools)tc[t]=(tc[t]||0)+1;
  $('#toolsUsed').replaceChildren(...Object.entries(tc).sort((a,b)=>b[1]-a[1]).slice(0,12).map(([t,n])=>{
    const b=button('',()=>{state.q=t;state.view='';change();scrollToList()},'tool');b.append(t,el('b','',n));return b;
  }));
  railBuilt=true;
}
function scrollToList(){$('#overview').setAttribute('aria-expanded','false');$('.toolbar').scrollIntoView({behavior:reduceMotion?'auto':'smooth',block:'start'})}

// ---------- Ticker: the newest leads ----------
let tickIndex=0,tickTimer;
function ticker(){
  const box=$('#ticker'),items=data.items.filter(live).slice().sort((a,b)=>Date.parse(b.published)-Date.parse(a.published)).slice(0,8);
  clearInterval(tickTimer);
  if(!items.length){box.replaceChildren();return}
  const showItem=()=>{
    const p=items[tickIndex++%items.length],b=button('',()=>detail(p),'tick');
    b.append(el('span','label','Just in'),el('span','t',cleanTitle(p.title)),el('span','w',(p.countries[0]||p.source)+', '+ago(p.published)));
    box.replaceChildren(b);
  };
  showItem();
  if(!reduceMotion)tickTimer=setInterval(()=>{if(!document.hidden&&!$('#ticker').matches(':hover,:focus-within'))showItem()},4800);
}

// ---------- URL state ----------
function change(){
  size=30;animate=true;
  $('#q').value=state.q;
  for(const [k,id,label] of [['region','#region','#selectedRegion'],['sort','#sort','#selectedSort']]){
    $(id).value=state[k];$(label).textContent=$(id).selectedOptions[0]?.text||state[k];
  }
  writeHash();
  render();
}
function writeHash(){
  const hash=new URLSearchParams();
  for(const k in defaults)if(state[k]!==defaults[k])hash.set(k,state[k]);
  history.replaceState(null,'',location.pathname+location.search+(hash.toString()?'#'+hash:''));
}
function load(){
  byId=new Map(data.items.map(p=>[p.id,p]));
  let dirty=false;
  for(const [id,e] of Object.entries(pipe)){const p=byId.get(id);if(p&&!e.snap){e.snap=snap(p);dirty=true}}
  for(const id of Object.keys(pipe))if(!pipe[id].snap&&!byId.has(id)){delete pipe[id];dirty=true}
  if(dirty)persist();
}
function init(){
  load();
  const asked=location.hash.slice(1),brief=new URLSearchParams(location.search).get('brief');
  const params=new URLSearchParams(asked);
  for(const k in defaults)state[k]=params.get(k)||defaults[k];
  if(params.get('direct')==='1')state.lane='direct';
  if(!Object.hasOwn(lanes,state.lane))state.lane='all';
  if(!Object.hasOwn(STAGES,state.st))state.st='saved';
  if(state.view!=='pipeline')state.view='';
  if(![...$('#sort').options].some(o=>o.value===state.sort))state.sort='mix';
  if(![...$('#region').options].some(o=>o.value===state.region))state.region='';
  if(![6,24,72,168,336].includes(+state.h))state.h='336';
  if(state.lane!=='opened'&&state.cat&&state.cat!==HT&&!catList().includes(state.cat))state.cat='';
  change();freshness();ticker();
  if(asked==='post')postProject();
  else if(asked==='privacy')privacy();
  if(brief){
    const p=data.items.find(x=>x.posted?.ref===brief);
    history.replaceState(null,'',location.pathname+location.hash);
    if(p)detail(p);else toast('That project is no longer open.');
  }
}
let typing;
$('#hideSmall input').onchange=e=>{state.all=e.target.checked?'':'1';state.view='';change()};
$('#q').oninput=e=>{clearTimeout(typing);typing=setTimeout(()=>{state.q=e.target.value;state.view='';change()},120)};
$('#region').onchange=e=>{state.region=e.target.value;state.view='';change()};
$('#sort').onchange=e=>{state.sort=e.target.value;change()};
$('#newOnly').onclick=()=>{state.fresh=state.fresh?'':'1';change()};
function switchView(view){
  clearTimeout(typing);
  if(state.view!==view)history.pushState(null,'',location.href);
  state.view=view;
  if(!view)state.st='saved';
  $('#overview').setAttribute('aria-expanded','false');
  change();
  window.scrollTo(0,0);
}
function goHome(){switchView('')}
$('#radarBtn').onclick=$('#backRadar').onclick=goHome;
$('#pipeBtn').onclick=()=>switchView('pipeline');
$('#overview').onclick=()=>{
  const btn=$('#overview'),open=btn.getAttribute('aria-expanded')!=='true';
  btn.setAttribute('aria-expanded',open);
  if(open)btn.scrollIntoView({block:'start'});
};
$('#more').onclick=()=>{size+=15;render()};
new IntersectionObserver(es=>{if(es.some(e=>e.isIntersecting)&&!$('#more').hidden){size+=15;render()}},{rootMargin:'400px'}).observe($('#more'));
// A new address after # (Back, Forward, a pasted link or an in-page link) re-reads the filters.
// The list keeps the leads already loaded when the filters are unchanged, and in-page links
// (#list, #post, #privacy) never reset the filters.
window.onhashchange=()=>{
  const h=location.hash.slice(1);
  if(h==='list'||h==='post'||h==='privacy'){
    writeHash();
    if(h==='post')postProject();else if(h==='privacy')privacy();
    return;
  }
  const before=JSON.stringify(state),keep=size;
  init();
  if(JSON.stringify(state)===before&&keep>size){size=keep;render()}
};

// ---------- Keyboard ----------
function focusCard(d){
  const cards=$$('#list article.lead');if(!cards.length)return;
  const at=cards.indexOf(document.activeElement?.closest('article'));
  const next=cards[at<0?(d>0?0:cards.length-1):Math.max(0,Math.min(cards.length-1,at+d))];
  if(at+d>=cards.length&&!$('#more').hidden){$('#more').click();return focusCard(d)}
  next.querySelector('.open')?.focus();next.scrollIntoView({block:'nearest',behavior:reduceMotion?'auto':'smooth'});
}
function focused(){const a=document.activeElement?.closest('article');return a&&byId.get(a.dataset.id)}
document.addEventListener('keydown',e=>{
  if(e.metaKey||e.ctrlKey||e.altKey)return;
  const typingNow=/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName);
  if(typingNow){if(e.key==='Escape'&&document.activeElement===$('#q')){$('#q').blur()}return}
  const k=e.key.toLowerCase();
  if(drawer.open){
    if(k==='j'||e.key==='ArrowRight'){e.preventDefault();step(1)}
    else if(k==='k'||e.key==='ArrowLeft'){e.preventDefault();step(-1)}
    else if(k==='s'&&open){setStage(open,stageOf(open)&&stageOf(open)!=='passed'?'':'saved');render();refreshDrawer()}
    else if(k==='x'&&open){const p=open;setStage(p,'passed');step(1);if(open===p)drawer.close()}
    else if(k==='v'&&open){markViewed(open.id);if(open.posted){if(respond(open))location.href=respond(open)}else window.open(open.url,'_blank','noopener,noreferrer')}
    return;
  }
  if(panel.open)return;
  if(e.key==='/'){e.preventDefault();$('#q').focus();return}
  if(k==='j'){e.preventDefault();focusCard(1)}
  else if(k==='k'){e.preventDefault();focusCard(-1)}
  else if(k==='p'){switchView(state.view==='pipeline'?'':'pipeline')}
  else if(e.key==='?'){shortcuts()}
  else{
    const p=focused();if(!p)return;
    if(k==='o'){detail(p)}
    else if(k==='s'){setStage(p,stageOf(p)&&stageOf(p)!=='passed'?'':'saved');render();$(`article[data-id="${CSS.escape(p.id)}"] .open`)?.focus()}
    else if(k==='x'){const cards=$$('#list article.lead'),i=cards.findIndex(a=>a.dataset.id===p.id);setStage(p,'passed');render();$$('#list article.lead')[Math.min(i,$$('#list article.lead').length-1)]?.querySelector('.open')?.focus()}
    else if(k==='v'){markViewed(p.id);if(p.posted){if(respond(p))location.href=respond(p)}else window.open(p.url,'_blank','noopener,noreferrer')}
  }
});

// ---------- Freshness and live refresh ----------
function freshness(){
  const last=data.meta.last_success?new Date(data.meta.last_success*1000).toISOString():data.meta.generated;
  const stale=Date.now()-Date.parse(last)>35*60000||!data.meta.healthy;
  $('#health').classList.toggle('off',stale);
  const n=data.items.filter(live).length;
  $('#fresh').textContent=n+' live leads, updated '+ago(last);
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
      const known=new Set(data.items.map(p=>p.id)),added=next.items.filter(p=>!known.has(p.id)).length;
      Object.assign(data,next);window.radar.data=data;const oldSize=size;
      load();render();size=oldSize;render();freshness();ticker();
      dispatchEvent(new Event('radar:data'));
      if(added)toast(added===1?'1 new lead just landed':added+' new leads just landed','Show newest',()=>{state.sort='new';change();scrollToList()});
    }
  }catch{ /* The embedded feed remains usable offline. */ }
  finally{checking=false}
}
init();setInterval(refresh,60000);document.addEventListener('visibilitychange',refresh);window.addEventListener('focus',refresh);
if(Date.now()-Date.parse(data.meta.generated)>900000)refresh();
