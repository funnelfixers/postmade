/* Daily editorial routine: independent of chat and manual creation. */
const DAILY={data:null, busy:false, started:false, timer:null};
const DAILY_STATES={pending:'Preparing…',planning:'Finding a story…',needs_input:'Needs an update',needs_shots:'Footage needed',prepared:'Waiting to edit',rendering:'Editing…',review:'Ready to review',approved:'Approved',posted:'Posted',skipped:'Skipped',failed:'Something went wrong',error:'Preparation failed',removed:'Draft removed',source_changed:'Source changed'};
function dailyInit(){
  if(DAILY.started || !$('#dailyToday')) return;
  DAILY.started=true;
  dailyLoad();
  DAILY.timer=setInterval(()=>{if(!DAILY.busy&&!$('#tab-posh').classList.contains('hidden'))dailyLoad()},5000);
}
async function dailyLoad(){
  if(DAILY.busy) return;
  try{const d=await api('/api/daily');if(!DAILY.busy && JSON.stringify(d)!==JSON.stringify(DAILY.data)){DAILY.data=d;dailyRender()}}
  catch(e){if(!DAILY.data)$('#dailyToday').innerHTML='<p class="hint">Today is temporarily unavailable.</p>'}
}
async function dailyCall(path,body,method='POST'){
  if(DAILY.busy)return false;
  DAILY.busy=true;
  try{DAILY.data=await (method==='PUT'?put(path,body):post(path,body));dailyRender();return true}
  catch(e){toast(e.message);return false}
  finally{DAILY.busy=false}
}
function dailyButton(text,action,run,primary=false){
  return `<button type="button" class="btn small ${primary?'primary':'ghost'}" data-daily-action="${action}" data-run="${esc(run?.id||'')}" data-version="${run?.item?.version??0}">${esc(text)}</button>`;
}
function dailyCard(r,old=false){
  const c=r.card||{},it=r.item,s=r.state,shots=r.coverage||[];
  let actions='';
  if(it && !['removed','source_changed'].includes(s))actions+=dailyButton(s==='review'?'Review / edit':'Open Reel','open',r,true);
  if(s==='review')actions+=dailyButton('Approve','approve',r);
  if(!['rendering','posted','skipped','removed','approved'].includes(s))actions+=dailyButton('Skip','skip',r);
  if(['needs_input','error'].includes(s)&&!old&&r.attempts<3)actions+=dailyButton('Try again','retry',r,true);
  if(s==='needs_input')actions+=dailyButton('Add project update','note',r);
  if(s==='source_changed')actions+=dailyButton('View notes','notes',r);
  if(s==='approved')actions+=dailyButton('Planning','plan',r);
  return `<article class="posh-card" style="margin:8px 0">
    <div class="pc-top"><span class="pc-kind">${old?esc(r.id):'Today’s Reel'}</span><span class="pc-pill">${esc(DAILY_STATES[s]||s)}</span></div>
    ${it?.thumb?`<button type="button" class="posh-made" data-daily-action="open" data-run="${esc(r.id)}"><i style="background-image:url('${esc(it.thumb)}')"></i><span><b>${esc(it.title||c.title||'Reel')}</b><small>View preview</small></span><em>Open</em></button>`:`<h3>${esc(c.title||it?.title||'Your daily content')}</h3>`}
    ${c.hook?`<p class="pc-hook">${lime(c.hook)}</p>`:''}
    ${r.source_topic?`<p class="pc-auto">Based on: ${esc(r.source_topic)}</p>`:''}
    ${r.reason?`<p class="pc-why">${esc(r.reason)}</p>`:''}
    ${r.question?`<p class="pc-why">${esc(r.question)}</p>`:''}
    ${it?.error?`<p class="hint">${esc(it.error)}</p>`:''}
    ${s==='needs_shots'?`<b>Shotlist · ${shots.filter(x=>x.ready).length}/${shots.length} ready</b>${shots.map(x=>`<div style="margin:10px 0"><p class="pc-why">${x.ready?'✓ ':''}${esc(x.instruction)}</p><button class="btn small ghost" type="button" data-daily-shot="${x.index}" data-run="${esc(r.id)}">${x.clip_id?'Replace clip':'Choose or upload clip'}</button>${x.clip_id&&!x.ready?' <span class="hint">Processing or unavailable</span>':''}</div>`).join('')}<p class="pc-auto">Posh will edit the Reel when all shots are ready.</p>`:''}
    ${s==='approved'?'<p class="pc-auto">Approved for planning. Nothing has been posted.</p>':''}
    <div class="row" style="flex-wrap:wrap">${actions}</div>
  </article>`;
}
function dailyRender(){
  const root=$('#dailyToday'),d=DAILY.data;if(!root||!d)return;
  const wasOpen=root.querySelector('details')?.open;
  root.innerHTML=`<div style="display:flex;align-items:center;justify-content:space-between;margin:8px 0"><b>Today</b><button type="button" class="btn small ghost" data-daily-action="settings">${d.settings.enabled?'Daily · '+esc(d.settings.time):'Daily off'} · Settings</button></div>
    ${d.today?dailyCard(d.today):`<div class="posh-card"><p class="pc-why">${d.full?'Review an earlier draft to free up space.':d.settings.enabled?'Posh prepares one Reel each day if an approved update is available.':'Prepare a Reel now or enable the morning routine.'}</p><div class="row">${!d.full?dailyButton('Prepare today’s Reel','run',null,true):''}${dailyButton('Use my own Reel','use',null)}</div></div>`}
    ${d.today&&!['pending','planning','rendering'].includes(d.today.state)?`<div style="margin-bottom:8px">${dailyButton('Use my own Reel','use',null)}</div>`:''}
    ${d.backlog.length?`<details ${wasOpen||d.full?'open':''}><summary>Earlier drafts · ${d.backlog.length}</summary>${d.backlog.map(x=>dailyCard(x,true)).join('')}</details>`:''}`;
  root.querySelectorAll('[data-daily-action]').forEach(b=>b.onclick=()=>dailyAction(b));
  root.querySelectorAll('[data-daily-shot]').forEach(b=>b.onclick=()=>dailyPicker(b.dataset.run,Number(b.dataset.dailyShot)));
}
function dailyRun(id){return [DAILY.data?.today,...(DAILY.data?.backlog||[])].find(r=>r?.id===id)}
async function dailyAction(b){
  const a=b.dataset.dailyAction,r=dailyRun(b.dataset.run);
  if(a==='settings')return dailySettings();
  if(a==='open'&&r?.item)return openItem(r.item.id);
  if(a==='plan')return tab('plan');
  if(a==='note'||a==='notes')return tab('knowledge');
  if(a==='use')return dailyUse();
  b.disabled=true;
  if(a==='run'||a==='retry')await dailyCall('/api/daily/run',{retry:a==='retry'});
  else if(['approve','skip'].includes(a)&&r)await dailyCall('/api/daily/'+encodeURIComponent(r.id)+'/action',{action:a,version:Number(b.dataset.version)});
  b.disabled=false;
}
function dailySheet(title,html){
  const sh=$('#poshSheet');
  sh.innerHTML=`<header class="sheet-top"><button class="back" type="button" data-close>←</button><h2>${esc(title)}</h2></header><div class="sheet-body">${html}</div>`;
  sh.classList.remove('hidden');sh.querySelector('[data-close]').onclick=()=>sh.classList.add('hidden');
  return sh;
}
function dailySettings(){
  const s=DAILY.data.settings,sh=dailySheet('Daily Reel',`<form data-daily-form>
    <label class="kb-consent"><input type="checkbox" name="enabled" ${s.enabled?'checked':''}><span><b>Generate one Reel per day</b><small>Only approved recent project updates and your library. Uses AI credits. Nothing publishes automatically.</small></span></label>
    <label class="field"><span>Time (${esc(s.timezone)})</span><input type="time" name="time" required value="${esc(s.time)}"></label>
    <p class="hint">Maximum 3 unreviewed rendered drafts. If footage is missing, Posh asks for the specific shots first.</p><button type="submit" class="btn primary">Save</button></form>`);
  const f=sh.querySelector('form');f.onsubmit=async e=>{e.preventDefault();const button=f.querySelector('button');button.disabled=true;
    if(await dailyCall('/api/daily/settings',{enabled:f.elements.enabled.checked,time:f.elements.time.value},'PUT'))sh.classList.add('hidden');else button.disabled=false};
}
async function dailyUse(){
  const sh=dailySheet('Use your own Reel','<p class="hint">Choose a completed Reel, including a remix.</p><div data-choices>Loading…</div>');
  try{
    const list=await api('/api/items?compact=true'),root=sh.querySelector('[data-choices]');if(!root)return;
    const items=list.filter(i=>i.kind==='reel'&&i.status==='ready'&&!i.archived&&i.publish?.status!=='posted');
    root.innerHTML=items.map(i=>`<button class="posh-made" type="button" data-item="${esc(i.id)}"><span><b>${esc(i.title||'Reel')}</b></span><em>Use for today</em></button>`).join('')||'<p class="hint">No unposted Reels yet.</p>';
    root.querySelectorAll('[data-item]').forEach(b=>b.onclick=async()=>{b.disabled=true;if(await dailyCall('/api/daily/use',{item_id:b.dataset.item}))sh.classList.add('hidden');else b.disabled=false});
  }catch(e){const root=sh.querySelector('[data-choices]');if(root)root.textContent=e.message}
}
async function dailyPicker(id,index){
  const shot=dailyRun(id)?.coverage?.find(s=>s.index===index);if(!shot)return;
  const sh=dailySheet('Required shot',`<p>${esc(shot.instruction)}</p><p class="hint">Choose footage that shows exactly this shot and is safe to share.</p><label class="btn primary">Upload video<input type="file" accept="video/*" data-upload style="display:none"></label><p class="hint" data-progress></p><div data-choices>Loading videos…</div>`);
  const attach=async cid=>{if(await dailyCall('/api/daily/'+encodeURIComponent(id)+'/attach',{index,clip_id:cid}))sh.classList.add('hidden')};
  sh.querySelector('[data-upload]').onchange=async e=>{const f=e.target.files[0];if(!f)return;const progress=sh.querySelector('[data-progress]');e.target.disabled=true;
    try{const cid=await uploadFile(f,shot.instruction,pct=>progress.textContent='Uploading… '+pct+'%');await attach(cid)}
    catch(err){progress.textContent=err.message}finally{e.target.disabled=false}};
  try{const clips=await api('/api/library'),root=sh.querySelector('[data-choices]');if(!root)return;
    root.innerHTML=clips.filter(c=>c.kind==='video'&&c.status==='ready'&&c.url).map(c=>`<button type="button" class="posh-made" data-clip="${esc(c.id)}">${c.thumb?`<i style="background-image:url('${esc(c.thumb)}')"></i>`:''}<span><b>${esc(String(c.note||c.desc||c.name||'Video').slice(0,100))}</b><small>${Math.round(c.dur||0)}s</small></span><em>Select</em></button>`).join('')||'<p class="hint">No ready videos yet.</p>';
    root.querySelectorAll('[data-clip]').forEach(b=>b.onclick=async()=>{b.disabled=true;await attach(b.dataset.clip);b.disabled=false});
  }catch(e){const root=sh.querySelector('[data-choices]');if(root)root.textContent=e.message}
}
if(typeof poshOn==='function'&&poshOn())dailyInit();
