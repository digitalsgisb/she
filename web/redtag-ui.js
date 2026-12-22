/* Safety genba / red-tag workspace. */
let genbaDate = new Intl.DateTimeFormat('en-CA', {timeZone:'Asia/Kuala_Lumpur', year:'numeric', month:'2-digit', day:'2-digit'}).format(new Date());
let genbaSettings = null;
let genbaRows = [];
let genbaShowCompleted=false;
const genbaCommittee = () => currentUser?.role==='safety_committee';
const genbaInbox = () => currentRoute()==='red-tag-pic';
const genbaRouteActive = () => ['red-tag','red-tag-pic'].includes(currentRoute());
const genbaManager = () => ['admin','executive'].includes(currentUser.role);
const genbaField = (name,label,max=200) => '<label>'+label+'<input name="'+name+'" maxlength="'+max+'" required></label>';
/* Type of stop and Rank choices come from Red tag lists (admins and executives edit them). */
const genbaStops = () => (genbaSettings?.stops||[]).map(s=>[s.code,s.title]);
const genbaRanks = () => (genbaSettings?.ranks||[]).map(r=>[r.code,r.title,r.note||'']);
function genbaClassification(name,label,choices) {
  return `<label>${label}<select name="${name}" required><option value="">Choose ${name==='rank'?'a rank':'a STOP type'}</option>${choices.map(([value,title])=>`<option value="${value}">${value} — ${title}</option>`).join('')}</select><small class="field-hint" data-classification-hint="${name}">${name==='rank'?'Choose the level of injury risk.':'Choose the hazard category.'}</small></label>`;
}
function genbaError(error, target=content) {
  let box=target.querySelector('[data-genba-error]');
  if(!box){box=document.createElement('p');box.className='form-error';box.dataset.genbaError='';target.prepend(box);}
  box.textContent=error.message;box.hidden=false;
}
/* Status colours: Open bright red, In progress yellow, awaiting review blue, Resolved/Closed bright green. */
const genbaStatusTone = status => ({'Open':'rt-tone-open','In progress':'rt-tone-progress','Resolved':'rt-tone-closed','Closed':'rt-tone-closed'})[status]||(/awaiting review/i.test(status||'')?'rt-tone-review':'');
/* The month heading already gives the year, so rows show just the day and month. */
const genbaShortDate=day=>/^\d{4}-\d{2}-\d{2}$/.test(day||'')?new Date(day+'T00:00:00').toLocaleDateString('en-GB',{day:'numeric',month:'short'}):day;
/* A PIC list has no month headings, so tags from an earlier year say so. */
const genbaPicDate=day=>genbaShortDate(day)+(String(day).slice(0,4)===genbaDate.slice(0,4)?'':' '+String(day).slice(0,4));
/* Sent back by SHE and not updated since. */
const genbaReturned=r=>r.status==='Open'&&Boolean(r.return_note);
function genbaTable(rows){
  return SHEStats.recordsTable(rows.map(r=>({genbaId:r.id,title:r.section,reference:r.red_tag_id,date:(isPicAccount()&&!isPicHistory()?genbaPicDate:genbaShortDate)(r.finding_date),
    context:[r.machine,r.pic].filter(Boolean).join(' · '),description:r.hazard,status:genbaReturned(r)?'Returned':/awaiting review/i.test(r.status)?'For review':r.status,statusTone:genbaStatusTone(r.status),
    photo_url:'/api/red-tags/'+r.id+'/photo',after_url:r.after_url,badge:r.imported?'AppSheet':''})));
}
/* The list is split by month (newest first), then by section (A–Z) inside each month. */
const genbaMonthName=(key,month='long')=>/^\d{4}-\d{2}$/.test(key)?new Date(key+'-01T00:00:00').toLocaleDateString('en-MY',{month,year:'numeric'}):key;
const genbaMonthKey=r=>String(r.finding_date||'').slice(0,7)||'Undated';
const genbaSectionName=r=>r.section||'No section';
function genbaGroupedTables(rows,isOpen=()=>true){
  const months=new Map();
  for(const r of rows){
    const key=genbaMonthKey(r);
    if(!months.has(key))months.set(key,new Map());
    const sections=months.get(key),section=genbaSectionName(r);
    if(!sections.has(section))sections.set(section,[]);
    sections.get(section).push(r);
  }
  const count=n=>n+' red '+(n===1?'tag':'tags');
  return [...months.keys()].sort().reverse().map((key,i)=>{
    const sections=months.get(key),total=[...sections.values()].reduce((sum,list)=>sum+list.length,0);
    return `<details class="genba-month" data-genba-month="${escapeHtml(key)}"${isOpen(key,i)?' open':''}><summary><h2>${escapeHtml(genbaMonthName(key))}</h2><span title="${count(total)}">${total}</span></summary>`
      +[...sections.keys()].sort((a,b)=>a.localeCompare(b)).map(name=>`<section class="genba-section-group" data-genba-section="${escapeHtml(name)}"><h3>${escapeHtml(name)} <small title="${count(sections.get(name).length)}">${sections.get(name).length}</small><span class="genba-section-month" aria-hidden="true">${escapeHtml(genbaMonthName(key,'short'))}</span></h3>${genbaTable(sections.get(name))}</section>`).join('')
      +'</details>';
  }).join('');
}
/* A PIC account's list: the tags in their own name, then the rest of their sections. */
function genbaPicTables(rows,isOpen){
  return [['mine','Assigned to you',rows.filter(r=>r.mine)],['section','Others in your section',rows.filter(r=>!r.mine)]].filter(([,,list])=>list.length).map(([key,title,list])=>{
    const sections=[...new Set(list.map(genbaSectionName))].sort((a,b)=>a.localeCompare(b));
    return `<details class="genba-month" data-genba-month="${key}"${isOpen(key)?' open':''}><summary><h2>${title}</h2><span>${list.length}</span></summary>`
      +sections.map(name=>{const tags=list.filter(r=>genbaSectionName(r)===name);return `<section class="genba-section-group" data-genba-section="${escapeHtml(name)}"><h3>${escapeHtml(name)} <small>${tags.length}</small></h3>${genbaTable(tags)}</section>`;}).join('')
      +'</details>';
  }).join('');
}
/* Month, section and status filters. Each list keeps its own choices and its own opened/closed months. */
const genbaListState={};
const genbaListKey=()=>genbaInbox()&&!isPicHistory()?'inbox':moduleView()==='history'?'history':'active';
const genbaState=()=>genbaListState[genbaListKey()]??={month:'',section:'',status:'',opened:new Map()};
const genbaStatusGroup=r=>({'Open':'Open','In progress':'In progress','Resolved':'Closed','Closed':'Closed'})[r.status]||'For review';
const genbaFacets={month:genbaMonthKey,section:genbaSectionName,status:genbaStatusGroup};
function genbaMatches(rows,state,except=''){
  return rows.filter(r=>Object.entries(genbaFacets).every(([name,value])=>name===except||!state[name]||value(r)===state[name]));
}
/* Choices with how many tags each would show, given the other filters. */
function genbaFacetCounts(rows,state,name){
  const counts=new Map();
  for(const r of genbaMatches(rows,state,name)){const value=genbaFacets[name](r);counts.set(value,(counts.get(value)||0)+1);}
  if(state[name]&&!counts.has(state[name]))counts.set(state[name],0);
  return counts;
}
function drawGenbaList(){
  const box=content.querySelector('[data-genba-records]');if(!box)return;
  const state=genbaState(),history=genbaListKey()==='history';
  const rows=genbaInbox()&&!isPicAccount()&&!genbaShowCompleted?genbaRows.filter(r=>!['Resolved','Closed'].includes(r.status)):genbaRows;
  const shown=genbaMatches(rows,state),filtered=Boolean(state.month||state.section||state.status);
  const filters=content.querySelector('[data-genba-filters]'),chips=content.querySelector('[data-genba-chips]');
  filters.hidden=!rows.length&&!filtered;
  const options=(name,all,label,order)=>{
    const counts=genbaFacetCounts(rows,state,name);
    const select=filters.querySelector(`[data-genba-filter="${name}"]`);
    select.innerHTML=`<option value="">${all}</option>`+[...counts.keys()].sort(order).map(value=>`<option value="${escapeHtml(value)}">${escapeHtml(label(value))}${value===state[name]?'':` (${counts.get(value)})`}</option>`).join('');
    if(isPicAccount())select.hidden=counts.size<2&&!state[name];
    select.value=state[name];select.classList.toggle('is-set',Boolean(state[name]));
  };
  options('month','All months',key=>genbaMonthName(key,'short'),(a,b)=>b.localeCompare(a));
  options('section','All sections',name=>name,(a,b)=>a.localeCompare(b));
  filters.querySelector('[data-genba-clear]').hidden=!filtered;
  const statuses=genbaFacetCounts(rows,state,'status'),total=genbaMatches(rows,state,'status').length;
  const focused=chips.contains(document.activeElement)?document.activeElement.dataset.genbaStatus:null;
  const groups=new Set(rows.map(genbaStatusGroup));
  chips.hidden=history||(groups.size<2&&!state.status);
  chips.innerHTML=chips.hidden?'':[['','All',total],...['Open','In progress','For review','Closed'].filter(name=>groups.has(name)||state.status===name).map(name=>[name,name,statuses.get(name)||0])].map(([value,label,n])=>`<button type="button" data-genba-status="${value}" aria-pressed="${state.status===value}">${label} <b>${n}</b></button>`).join('');
  if(focused!==null)[...chips.children].find(node=>node.dataset.genbaStatus===focused)?.focus();
  // Filtering opens every matching month. Otherwise History starts with only the newest month open.
  box.innerHTML=shown.length?(isPicAccount()&&!history?genbaPicTables:genbaGroupedTables)(shown,(key,i)=>filtered||(state.opened.get(key)??(!history||i===0)))
    :`<p class="category-empty">${filtered?'No matches.':isPicAccount()?(genbaSettings.sections.length?(history?'No closed red tags yet.':'No open red tags.'):'No section linked yet. Ask SHE to link your PIC name.'):genbaInbox()?'No cases assigned to you.':history?'No closed red tags yet.':'No open red tags.'}</p>`;
  box.querySelectorAll('[data-genba-month]>summary').forEach(summary=>summary.onclick=()=>{summary.parentElement.classList.add('is-toggled');if(!filtered)state.opened.set(summary.parentElement.dataset.genbaMonth,!summary.parentElement.open);});
  const byId=new Map(shown.map(r=>[String(r.id),r]));
  box.querySelectorAll('[data-genba-id]').forEach(button=>{
    const r=byId.get(button.dataset.genbaId);
    button.setAttribute('aria-label',[r.section,r.red_tag_id,r.hazard].filter(Boolean).join(', '));
    button.onclick=()=>genbaDetail(button.dataset.genbaId);
  });
}
function bindGenbaFilters(){
  const change=(name,value)=>{
    genbaState()[name]=value;drawGenbaList();
    // Deep in the list, jump back so the first match sits just under the pinned filters.
    const filters=content.querySelector('[data-genba-filters]'),box=content.querySelector('[data-genba-records]');
    const gap=box.getBoundingClientRect().top-filters.getBoundingClientRect().bottom;
    if(gap<0)window.scrollBy({top:gap,behavior:'instant'});
  };
  content.querySelectorAll('[data-genba-filter]').forEach(select=>select.onchange=()=>change(select.dataset.genbaFilter,select.value));
  content.querySelector('[data-genba-chips]').onclick=event=>{const chip=event.target.closest('[data-genba-status]');if(chip)change('status',chip.dataset.genbaStatus);};
  content.querySelector('[data-genba-clear]').onclick=()=>{Object.assign(genbaState(),{month:'',section:''});change('status','');content.querySelector('[data-genba-filter="month"]').focus({preventScroll:true});};
}
async function refreshGenbaSource(){
  if(currentRoute()==='red-tag-home')await loadFindingModuleHome('red-tag-home');
  else if(genbaRouteActive())await renderGenba();
}
let genbaRenderSequence=0;
async function renderGenba(quiet=false){
  const sequence=++genbaRenderSequence,route=currentRoute(),hash=location.hash;
  if(!quiet)renderSafetyModuleContent('<div class="page inner-page"><div class="loading-panel">'+SHEUI.skeleton('cards',3,'Loading findings')+'</div></div>');
  try{
    const [config,result]=await Promise.all([api('/api/red-tags/settings'),api(genbaInbox()&&!isPicAccount()?'/api/red-tags?inbox=1':'/api/red-tags?view='+(moduleView()==='history'?'history':'active'))]);
    if(!genbaRouteActive()||currentRoute()!==route||location.hash!==hash||sequence!==genbaRenderSequence)return;
    content.querySelector('[data-genba-error]')?.remove();
    if(quiet&&JSON.stringify(result.findings)===JSON.stringify(genbaRows))return;
    genbaSettings=config;genbaRows=result.findings;
    if(quiet&&content.querySelector('[data-genba-records]')){drawGenbaList();return;}
    const history=moduleView()==='history';
    const title=isPicHistory()?'History':isPicAccount()?'My red tags':genbaInbox()?'Assigned to me':history?'History':'Findings';
    const lead=genbaInbox()&&!isPicAccount()?'Cases assigned to you as PIC.':'';
    const action=genbaInbox()?'':history?(genbaCommittee()?'':'<a class="secondary-button" href="/api/red-tags/export?view=history" download>Export CSV</a>'):'<a class="primary-button" href="#/red-tag?new=1" aria-label="New red tag">+ New</a>';
    renderSafetyModuleContent(`<div class="page inner-page"><div class="page-heading genba-compact-heading"><div><h1>${title}</h1>${lead?`<p>${lead}</p>`:''}</div><div class="genba-heading-actions"><small class="genba-live-status" role="status">Live</small>${action}</div></div>${genbaInbox()&&!isPicAccount()?`<label class="genba-completed-toggle"><input id="genbaCompleted" type="checkbox" ${genbaShowCompleted?'checked':''}> Show completed</label>`:''}<div class="genba-chips" data-genba-chips role="group" aria-label="Filter by status" hidden></div><div class="genba-filters" data-genba-filters><select data-genba-filter="month" aria-label="Month"></select><select data-genba-filter="section" aria-label="Section"></select><button type="button" class="genba-clear" data-genba-clear hidden>Clear</button></div><div data-genba-records></div></div>`);
    bindGenbaFilters();drawGenbaList();
    SHEStats.bindEvidence(content.querySelector('[data-genba-records]'));
    document.getElementById('genbaCompleted')?.addEventListener('change',event=>{genbaShowCompleted=event.target.checked;drawGenbaList();});
  }catch(error){if(genbaRouteActive()&&location.hash===hash&&sequence===genbaRenderSequence)genbaError(error);}
}

function genbaFindingGuide(form) {
  form.noValidate=true;
  form.classList.add('committee-guide');
  document.getElementById('modalTitle').textContent='Let’s make it safer';
  for(const [name,label] of [['finding_date','Walk date'],['pic','Person in charge (PIC)'],['hazard','What’s the hazard?'],['recommendation','What should happen next?']])form.elements.namedItem(name).closest('label').childNodes[0].textContent=label;
  for(const [name,hint] of [['machine','e.g. Packing line conveyor'],['hazard','What could hurt someone? Where is it?'],['recommendation','Describe the fix or safer way to work.'],['rank','Your team’s risk rank'],['type_of_stop','Your team’s stop category']])form.elements.namedItem(name).placeholder=hint;
  const definitions=[['Where','Pinpoint the hazard','Choose the place and the person responsible.',['finding_date','section','machine','pic']],['What happened','Show us what you found','A clear photo and a few words make follow-up easier.',['hazard','photo']],['Next action','Turn it into an action','Suggest a fix and classify the finding for SHE.',['recommendation','type_of_stop','rank','status']]];
  const progress=document.createElement('div');progress.className='committee-stepper';progress.setAttribute('aria-label','Finding progress');
  progress.innerHTML=definitions.map(([label],i)=>`<span data-guide-dot="${i}"><b>${i+1}</b>${label}</span>`).join('');
  form.prepend(progress);
  const panels=definitions.map(([label,title,detail,names],i)=>{
    const panel=document.createElement('fieldset');panel.className='committee-step';panel.dataset.step=i;
    panel.innerHTML=`<legend>${title}</legend><p class="committee-step-description">${detail}</p>`;
    for(const name of names){if(name==='photo'){panel.append(form.querySelector('[data-media-before]'));continue;}const control=form.elements.namedItem(name);panel.append(control.closest('label'));}
    if(i===2){const recap=document.createElement('div');recap.className='committee-recap';panel.insertBefore(recap,panel.querySelector('label'));}
    form.append(panel);return panel;
  });
  form.querySelectorAll('.genba-fields').forEach(node=>node.remove());
  form.querySelectorAll(':scope > .field-hint').forEach(node=>node.remove());
  const error=form.querySelector('[data-genba-error]'),actions=form.querySelector('.modal-actions');form.append(error,actions);
  actions.classList.add('committee-guide-actions');
  const cancel=document.getElementById('genbaCancel');cancel.classList.add('committee-cancel');
  const back=document.createElement('button');back.type='button';back.className='secondary-button';back.textContent='Back';
  const next=document.createElement('button');next.type='button';next.className='primary-button';next.textContent='Continue →';
  const save=actions.querySelector('[type=submit]');actions.insertBefore(back,save);actions.append(next);
  let step=0;
  const valid=index=>{const invalid=[...panels[index].querySelectorAll('input,select,textarea')].find(el=>!el.checkValidity());if(invalid){invalid.reportValidity();invalid.focus();return false;}return true;};
  const show=(index,focus=true)=>{
    if(focus)form.dataset.stepDir=index<step?'back':'forward';step=index;panels.forEach((panel,i)=>panel.hidden=i!==step);
    progress.querySelectorAll('[data-guide-dot]').forEach((node,i)=>{node.classList.toggle('current',i===step);node.classList.toggle('complete',i<step);if(i===step)node.setAttribute('aria-current','step');else node.removeAttribute('aria-current');});
    back.hidden=step===0;next.hidden=step===2;save.hidden=step!==2;cancel.hidden=step!==0;
    if(step===2)form.querySelector('.committee-recap').innerHTML=`<span>${icon('tag',18)} Ready for SHE follow-up</span><strong>${escapeHtml(form.elements.section.value)} · ${escapeHtml(form.elements.machine.value)}</strong><small>PIC: ${escapeHtml(form.elements.pic.value)}</small>`;
    if(focus){panels[step].querySelector('legend').tabIndex=-1;panels[step].querySelector('legend').focus();panels[step].scrollIntoView({block:'start',behavior:'smooth'});}
  };
  next.onclick=()=>{if(valid(step))show(step+1);};back.onclick=()=>show(step-1);show(0,false);
  return {ready(){if(step<2){next.click();return false;}for(let i=0;i<3;i++){if(![...panels[i].querySelectorAll('input,select,textarea')].every(el=>el.checkValidity())){show(i);valid(i);return false;}}return true;}};
}

function genbaNew() {
  const config=genbaSettings;
  modalBody.innerHTML='<h2 id="modalTitle">New genba finding</h2><form id="genbaForm" class="genba-form stacked-form"><div class="genba-fields"><label>Date<input name="finding_date" type="date" value="'+genbaDate+'" required></label><label>Section<select name="section" id="genbaSection" required>'+config.sections.map(s=>'<option>'+escapeHtml(s.name)+'</option>').join('')+'</select></label><label>PIC<select name="pic" id="genbaPic" required></select><small id="genbaAssignmentHint" class="field-hint"></small></label>'+genbaField('machine','Machine / Equipment')+'</div><label>Hazard identified<textarea name="hazard" maxlength="4000" rows="3" required></textarea></label><div class="genba-media-field" data-media-before></div><div class="genba-fields">'+genbaField('type_of_stop','Type of stop',100)+genbaField('rank','Rank',100)+'<label>Status<select name="status">'+(genbaManager()?['Open','In progress','Resolved','Closed']:['Open','In progress']).map(s=>'<option>'+s+'</option>').join('')+'</select></label><label>Issue by<input value="'+escapeHtml(currentUser.display_name)+'" readonly></label></div><label>Recommendation<textarea name="recommendation" maxlength="4000" rows="3" required></textarea></label><p class="form-error" data-genba-error hidden></p><div class="modal-actions"><button type="button" class="secondary-button" id="genbaCancel">Cancel</button><button class="primary-button" type="submit">Save finding</button></div></form>';
  modalBackdrop.hidden=false;
  const form=document.getElementById('genbaForm');
  for(const [name,label,choices] of [['type_of_stop','Type of stop',genbaStops()],['rank','Rank',genbaRanks()]]){
    form.elements.namedItem(name).closest('label').outerHTML=genbaClassification(name,label,choices);
    const select=form.elements.namedItem(name);
    select.onchange=()=>{const choice=choices.find(row=>row[0]===select.value);form.querySelector(`[data-classification-hint="${name}"]`).textContent=choice?choice.slice(1).filter(Boolean).join(' — '):(name==='rank'?'Choose the level of injury risk.':'Choose the hazard category.');};
  }
  const media=SHEMediaPicker.mount(form.querySelector('[data-media-before]'),{label:'Hazard photos and video',required:true,requiredMessage:'Add a photo of the hazard.'});
  const guide=genbaCommittee()?genbaFindingGuide(form):null;
  const section=form.elements.section, pic=form.elements.pic;
  const pics=()=>{pic.innerHTML=config.sections.find(s=>s.name===section.value).pics.map(p=>'<option>'+escapeHtml(p)+'</option>').join('');};
  const assignmentHint=()=>{const linked=config.assignments.some(a=>a.section===section.value&&a.pic===pic.value);document.getElementById('genbaAssignmentHint').textContent=linked?'This finding will appear in the assigned PIC account.':'PIC login not linked yet. Ask SHE to link this PIC to receive actions.';};
  section.onchange=()=>{pics();assignmentHint();};pic.onchange=assignmentHint;pics();assignmentHint();
  document.getElementById('genbaCancel').onclick=closeModal;
  let pending=null;
  form.onsubmit=async e=>{
    e.preventDefault();if(guide&&!guide.ready())return;const button=form.querySelector('[type=submit]');button.disabled=true;
    try {
      const evidence=await media.value();if(!evidence.photos.length)throw new Error('Add a photo of the hazard.');
      const draft=Object.fromEntries(new FormData(form));
      draft.photos=evidence.photos;if(evidence.video)draft.video=evidence.video;draft.settings_revision=config.revision;
      const fingerprint=JSON.stringify(draft);
      if(!pending||pending.fingerprint!==fingerprint)pending={fingerprint,body:{...draft,request_key:crypto.randomUUID()}};
      const result=await api('/api/red-tags','POST',pending.body);
      genbaDate=result.finding.finding_date;closeModal();notify('Finding saved: '+result.finding.red_tag_id);if(genbaRouteActive())await renderGenba();
    }catch(error){genbaError(error,form);}finally{button.disabled=false;}
  };
}
/* Executives correct a red tag's details (date, area, people, classification and wording). The tag ID,
   photos and status stay; the server logs what changed in the action history. */
async function genbaEditDetails(r) {
  const route=currentRoute();
  let config=genbaSettings;
  try{if(!config)config=genbaSettings=await api('/api/red-tags/settings');}catch(error){genbaError(error,modalBody);return;}
  if(currentRoute()!==route||modalBackdrop.hidden)return;
  const option=(value,current,label=value)=>'<option value="'+escapeHtml(value)+'"'+(value===current?' selected':'')+'>'+escapeHtml(label)+'</option>';
  const known=config.sections.some(s=>s.name===r.section);
  const choices=(list,current)=>(list.some(([v])=>v===current)?'':option(current,current,current+' (current)'))+list.map(([v,t])=>option(v,current,v+' — '+t)).join('');
  modalBody.innerHTML='<h2 id="modalTitle">Edit '+escapeHtml(r.red_tag_id)+'</h2>'
    +(r.imported?'<p class="rt-source">'+RedTagTracker.stamp(r)+'<span>Imported from AppSheet. If this record is changed again in AppSheet, the next sync replaces these details.</span></p>':'')
    +'<form id="genbaEditForm" class="genba-form stacked-form" novalidate><div class="genba-fields">'
    +'<label>Date<input name="finding_date" type="date" value="'+escapeHtml(r.finding_date)+'" required></label>'
    +'<label>Machine / Equipment<input name="machine" maxlength="200" required value="'+escapeHtml(r.machine)+'"></label>'
    +'<label>Section<select name="section" required>'+(known?'':option(r.section,r.section,r.section+' (current)'))+config.sections.map(x=>option(x.name,r.section)).join('')+'</select></label>'
    +'<label>PIC<select name="pic" required></select></label>'
    +'<label>Type of stop<select name="type_of_stop" required>'+choices(genbaStops(),r.type_of_stop)+'</select></label>'
    +'<label>Rank<select name="rank" required>'+choices(genbaRanks(),r.rank)+'</select></label></div>'
    +'<label>Hazard identified<textarea name="hazard" maxlength="4000" rows="3" required>'+escapeHtml(r.hazard)+'</textarea></label>'
    +'<label>Recommendation<textarea name="recommendation" maxlength="4000" rows="3" required>'+escapeHtml(r.recommendation)+'</textarea></label>'
    +'<p class="field-hint">The tag ID, photos and status stay the same. The change is recorded in the action history.</p>'
    +'<p class="form-error" data-genba-error hidden></p>'
    +'<div class="modal-actions"><button type="button" class="secondary-button" id="genbaEditCancel">Cancel</button><button type="submit" class="primary-button">Save details</button></div></form>';
  const form=document.getElementById('genbaEditForm'),section=form.elements.section,pic=form.elements.pic;
  const pics=()=>{const found=config.sections.find(x=>x.name===section.value);const list=found?found.pics:[];const keep=section.value===r.section&&!list.includes(r.pic);
    pic.innerHTML=(keep?option(r.pic,r.pic,r.pic+' (current)'):'')+list.map(p=>option(p,section.value===r.section?r.pic:'')).join('');};
  section.onchange=pics;pics();
  form.elements.finding_date.focus();
  document.getElementById('genbaEditCancel').onclick=()=>genbaDetail(r.id);
  form.onsubmit=async event=>{
    event.preventDefault();
    const button=form.querySelector('[type=submit]');if(form.dataset.sending)return;
    const data=Object.fromEntries(new FormData(form));
    const empty=[...form.elements].find(el=>el.required&&!String(el.value).trim());
    if(empty){empty.focus();genbaError(new Error('Fill in every field before saving.'),form);return;}
    form.dataset.sending='1';button.disabled=true;button.textContent='Saving…';
    try{
      await api('/api/red-tags/'+r.id+'/details','PATCH',{...data,revision:r.revision});
      notify('Details saved: '+r.red_tag_id);
      await genbaDetail(r.id);
      refreshGenbaSource().catch(()=>{});
    }catch(error){genbaError(error,form);delete form.dataset.sending;button.disabled=false;button.textContent='Save details';}
  };
}

/* Executives send an update back to the PIC: the tag opens again and shows the reason. */
function genbaReturn(r) {
  modalBody.innerHTML='<h2 id="modalTitle">Return '+escapeHtml(r.red_tag_id)+'</h2><p class="modal-description">It opens again for the PIC. The last update stays in the history.</p>'
    +'<form id="genbaReturnForm" class="genba-form stacked-form" novalidate><label>What needs to be corrected?<textarea name="reason" maxlength="1000" rows="4" required></textarea></label>'
    +'<p class="form-error" data-genba-error hidden></p><div class="modal-actions"><button type="button" class="secondary-button" id="genbaReturnCancel">Cancel</button><button type="submit" class="primary-button">Return red tag</button></div></form>';
  const form=document.getElementById('genbaReturnForm');
  form.elements.reason.focus();
  document.getElementById('genbaReturnCancel').onclick=()=>genbaDetail(r.id);
  form.onsubmit=async event=>{
    event.preventDefault();
    const button=form.querySelector('[type=submit]'),reason=form.elements.reason.value.trim();
    if(!reason){form.elements.reason.focus();genbaError(new Error('Say what needs to be corrected.'),form);return;}
    button.disabled=true;
    try{
      await api('/api/red-tags/'+r.id+'/return','POST',{reason,revision:r.revision});
      notify('Red tag returned: '+r.red_tag_id);
      await genbaDetail(r.id);
      refreshGenbaSource().catch(()=>{});
    }catch(error){genbaError(error,form);button.disabled=false;}
  };
}

async function genbaDetail(id) {
  try {
    const route=currentRoute();const result=await api('/api/red-tags/'+id);if((!genbaRouteActive()&&!['red-tag-home','red-tag-dashboard','red-tag-monthly'].includes(currentRoute()))||currentRoute()!==route)return;const r=result.finding;
    const simplePIC=genbaInbox()&&!genbaManager();
    const canUpdate=(!simplePIC||!['Resolved','Closed'].includes(r.status));
    modalBody.innerHTML='<h2 id="modalTitle">'+escapeHtml(r.red_tag_id)+'</h2>'+(r.imported?'<p class="rt-source">'+RedTagTracker.stamp(r)+'<span>Imported from AppSheet'+(r.source?.synced_at?', last synced '+escapeHtml(new Date(r.source.synced_at*1000).toLocaleString('en-MY',{timeZone:'Asia/Kuala_Lumpur',day:'numeric',month:'short',year:'numeric',hour:'numeric',minute:'2-digit'})):'')+'. Changes made in AppSheet still update this tag.</span></p>':'')+(genbaReturned(r)?'<div class="genba-returned"><strong>Returned by SHE</strong><p class="genba-text">'+escapeHtml(r.return_note)+'</p></div>':'')+SHEMediaPicker.gallery(r.media||[{kind:'photo',url:'/api/red-tags/'+r.id+'/photo'}],{label:'Before'})+'<dl class="genba-details">'+[['Date',r.finding_date],['Section',r.section],['Machine / Equipment',r.machine],['PIC',r.pic],['Type of stop',r.type_of_stop],['Rank',r.rank],['Status',r.status],['Issue by',r.issued_by],['Printed',r.printed_at?new Date(r.printed_at*1000).toLocaleDateString('en-MY',{timeZone:'Asia/Kuala_Lumpur',day:'numeric',month:'short',year:'numeric'})+(r.printed_by?' by '+r.printed_by:''):'Not yet']].map(([k,v])=>'<dt>'+k+'</dt><dd>'+escapeHtml(v)+'</dd>').join('')+'</dl><h3>Hazard identified</h3><p class="genba-text">'+escapeHtml(r.hazard)+'</p><h3>Recommendation</h3><p class="genba-text">'+escapeHtml(r.recommendation)+'</p><h3>Action history</h3>'+result.updates.map(u=>'<div class="genba-update"><strong>'+escapeHtml(u.actor)+' · '+escapeHtml(u.status)+'</strong><small>'+escapeHtml(new Date(u.created_at*1000).toLocaleString('en-MY',{timeZone:'Asia/Kuala_Lumpur'}))+'</small><p class="genba-text">'+escapeHtml(u.note)+'</p>'+SHEMediaPicker.gallery(u.media||(u.has_after_photo?[{kind:'photo',url:'/api/red-tags/'+r.id+'/updates/'+u.id+'/photo'}]:[]),{label:'After'})+'</div>').join('')+(!result.updates.length?'<p>No action updates yet.</p>':'')+(canUpdate?'<form id="genbaUpdate" class="stacked-form"><label>Status<select name="status">'+(genbaManager()?['Open','In progress','Action taken · awaiting review','Resolved','Closed']:['Open','In progress','Closed']).map(s=>'<option '+(s===r.status?'selected':'')+'>'+s+'</option>').join('')+'</select></label><label>Action note<textarea name="note" maxlength="2000" rows="3" required></textarea></label><div class="genba-media-field" data-media-after></div><p class="form-error" data-genba-error hidden></p><button type="submit" class="primary-button">Save action</button></form>':'')+'<div class="modal-actions genba-detail-actions"><button id="genbaDetailClose" class="secondary-button">Close</button></div>';
    mountFindingWorkOrder(modalBody,'red-tag',r.id,modalBody.querySelector('.genba-details'));
    if(simplePIC){
      const details=modalBody.querySelector('.genba-details');const disclosure=document.createElement('details');disclosure.className='genba-more-details';disclosure.innerHTML='<summary>Finding details</summary>';details.replaceWith(disclosure);disclosure.append(details);
      const actionForm=modalBody.querySelector('#genbaUpdate');
      if(actionForm){
        actionForm.classList.add('genba-pic-action');
        actionForm.innerHTML='<div class="genba-action-intro"><strong>Fixed it?</strong><p>Describe the fix and add an after photo to close this red tag.</p></div><input type="hidden" name="status" value="Closed"><label>What did you do?<textarea name="note" maxlength="2000" rows="3" placeholder="For example: Replaced the damaged machine guard." required></textarea></label><div class="genba-media-field" data-media-after></div><p class="form-error" data-genba-error hidden></p><button type="submit" class="primary-button">Close red tag</button><button type="submit" class="secondary-button" data-save-progress>Save progress for later</button>';
        actionForm.draftKey='genba-action-draft:'+currentUser.id+':'+r.id;
        /* The note and photos are kept on this phone until sent; a video is too large to keep. */
        const saveDraft=()=>{try{localStorage.setItem(actionForm.draftKey,JSON.stringify({note:actionForm.elements.note.value,photos:actionForm.media?.photos()||[]}));}catch{ /* Keep the live composer usable when device storage is full. */ }};
        actionForm.elements.note.addEventListener('input',saveDraft);
        actionForm.saveDraft=saveDraft;
      }
    }
    const updateForm=modalBody.querySelector('#genbaUpdate');
    if(updateForm){
      updateForm.media=SHEMediaPicker.mount(updateForm.querySelector('[data-media-after]'),{label:'After photos and video',onChange:()=>updateForm.saveDraft?.()});
      if(updateForm.draftKey){try{const draft=JSON.parse(localStorage.getItem(updateForm.draftKey)||'null');if(draft){updateForm.elements.note.value=draft.note||'';updateForm.media.restore(draft.photos||(draft.photo?[draft.photo]:[]));}}catch{ /* Ignore an obsolete device draft. */ }}
    }
    modalBackdrop.hidden=false;
    document.getElementById('genbaDetailClose').onclick=closeModal;
    if(genbaManager()){
      document.getElementById('genbaDetailClose').insertAdjacentHTML('beforebegin','<button type="button" id="genbaDelete" class="genba-delete-button">Delete red tag</button><button type="button" id="genbaEdit" class="secondary-button">Edit details</button>');
      document.getElementById('genbaEdit').onclick=()=>genbaEditDetails(r);
      if(r.status!=='Open'){
        document.getElementById('genbaEdit').insertAdjacentHTML('beforebegin','<button type="button" id="genbaReturn" class="secondary-button">Return</button>');
        document.getElementById('genbaReturn').onclick=()=>genbaReturn(r);
      }
      document.getElementById('genbaDelete').onclick=async event=>{
        if(!window.confirm('Delete '+r.red_tag_id+' from '+r.section+'?\n\nThis permanently removes the finding, its photos and action history.'))return;
        const button=event.currentTarget,buttons=[...modalBackdrop.querySelectorAll('button')].map(node=>[node,node.disabled]);
        buttons.forEach(([node])=>node.disabled=true);button.textContent='Deleting…';
        try{
          await api('/api/red-tags/'+r.id,'DELETE',{revision:r.revision});
          closeModal();notify('Red tag deleted: '+r.red_tag_id);
          if(currentRoute()===route){
            if(location.hash.split('/')[2])location.hash='#/'+route;
            else await refreshGenbaSource();
          }
        }catch(error){genbaError(error,modalBody);}
        finally{buttons.forEach(([node,disabled])=>node.disabled=disabled);button.textContent='Delete red tag';}
      };
    }
    document.getElementById('genbaUpdate')?.addEventListener('submit',async e=>{
      e.preventDefault();const form=e.target,button=e.submitter||form.querySelector('[type=submit]');if(form.dataset.sending)return;form.dataset.sending='1';const originalLabel=button.textContent;form.querySelectorAll('[type=submit]').forEach(b=>b.disabled=true);button.textContent='Sending…';
      try{const data=Object.fromEntries(new FormData(form));if(e.submitter?.hasAttribute('data-save-progress'))data.status='In progress';const evidence=await form.media.value();if(evidence.photos.length)data.after_photos=evidence.photos;if(evidence.video)data.after_video=evidence.video;if(data.status==='Action taken · awaiting review'&&!evidence.photos.length)throw new Error('Add an after photo to send your completed action to SHE.');if(data.status==='Closed'&&!genbaManager()&&!evidence.photos.length)throw new Error('Add an after photo to close this red tag.');await api('/api/red-tags/'+r.id,'PATCH',{...data,revision:r.revision});if(simplePIC){try{localStorage.removeItem(form.draftKey);}catch{}}notify(data.status==='Closed'?'Red tag closed.':simplePIC?'Your action was saved.':'Action saved.');await genbaDetail(r.id);await refreshGenbaSource();}catch(error){genbaError(error,form);}finally{delete form.dataset.sending;form.querySelectorAll('[type=submit]').forEach(b=>b.disabled=false);button.textContent=originalLabel;}
    });
  }catch(error){genbaError(error);}
}
/* Red tag lists (admins and executives): the sections and their PICs with each PIC's login account,
   and the Type of stop and Rank choices. Saved red tags keep the values they were saved with. */
function genbaMaster() {
  const config=genbaSettings, accounts=config.accounts||[];
  const icon=path=>'<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+path+'</svg>';
  const ICON={up:icon('<path d="m6 15 6-6 6 6"/>'),down:icon('<path d="m6 9 6 6 6-6"/>'),remove:icon('<path d="M6 6l12 12M18 6 6 18"/>')};
  const tabs=[['sections','Sections & PICs'],['stops','Type of stop'],['ranks','Rank']];
  modalBody.innerHTML='<h2 id="modalTitle">Red tag lists</h2><p class="modal-description">These are the choices in the red tag forms. Red tags already saved keep the values they were saved with.</p>'
    +'<div class="rl-tabs" role="tablist" aria-label="Lists">'+tabs.map(([key,label],i)=>'<button type="button" role="tab" id="rlTab-'+key+'" aria-controls="rlPanel-'+key+'" aria-selected="'+(i===0)+'" tabindex="'+(i===0?0:-1)+'" data-rl-tab="'+key+'">'+escapeHtml(label)+'<span class="rl-count" data-rl-count="'+key+'"></span></button>').join('')+'</div>'
    +'<form id="genbaMasterForm" class="rl-form" novalidate>'
    +'<section class="rl-panel" role="tabpanel" id="rlPanel-sections" aria-labelledby="rlTab-sections" data-rl-panel="sections"><p class="rl-help">Link a PIC to a login so their red tags appear under Assigned to me.</p><div class="rl-sections"></div><button type="button" class="rl-add" data-rl-add-section>+ Add section</button></section>'
    +'<section class="rl-panel" role="tabpanel" id="rlPanel-stops" aria-labelledby="rlTab-stops" data-rl-panel="stops" hidden><p class="rl-help">The order here is the order in the dropdown.</p><ol class="rl-rows" data-rl-list="stops"></ol><button type="button" class="rl-add" data-rl-add="stops">+ Add type of stop</button></section>'
    +'<section class="rl-panel" role="tabpanel" id="rlPanel-ranks" aria-labelledby="rlTab-ranks" data-rl-panel="ranks" hidden><p class="rl-help">The description shows under the Rank field when someone chooses it.</p><ol class="rl-rows" data-rl-list="ranks"></ol><button type="button" class="rl-add" data-rl-add="ranks">+ Add rank</button></section>'
    +'<div class="rl-foot"><p class="form-error" data-genba-error hidden></p><div class="modal-actions"><button id="genbaMasterCancel" type="button" class="secondary-button">Cancel</button><button type="submit" class="primary-button">Save lists</button></div></div></form>';
  modalBackdrop.hidden=false;
  const form=document.getElementById('genbaMasterForm'), sectionsBox=form.querySelector('.rl-sections');
  const links=new Map(config.assignments.map(a=>[JSON.stringify([a.section,a.pic]),a.user_id]));
  const input=(attr,value,label,max,extra='')=>'<input '+attr+' value="'+escapeHtml(value)+'" aria-label="'+escapeHtml(label)+'" maxlength="'+max+'" required'+extra+'>';
  const tools='<span class="rl-tools"><button type="button" class="rl-icon" data-rl-move="-1" aria-label="Move up">'+ICON.up+'</button><button type="button" class="rl-icon" data-rl-move="1" aria-label="Move down">'+ICON.down+'</button><button type="button" class="rl-icon is-remove" data-rl-remove aria-label="Remove">'+ICON.remove+'</button></span>';

  const picRow=(pic,account)=>{const li=document.createElement('li');li.className='rl-pic';
    li.innerHTML=input('data-pic',pic,'PIC name',80,' placeholder="PIC name"')+'<select data-account aria-label="Login account"><option value="">No login linked</option>'+accounts.map(a=>'<option value="'+a.id+'"'+(a.id===account?' selected':'')+'>'+escapeHtml(a.name)+' (@'+escapeHtml(a.username)+')</option>').join('')+'</select><button type="button" class="rl-icon is-remove" data-rl-remove aria-label="Remove PIC">'+ICON.remove+'</button>';
    return li;};
  const addSection=(s={name:'',pics:['']},focus=false)=>{const box=document.createElement('fieldset');box.className='rl-section';
    box.innerHTML='<div class="rl-section-head">'+input('data-section',s.name,'Section name',100,' placeholder="Section name"')+tools+'</div><ul class="rl-pics"></ul><button type="button" class="rl-link" data-rl-add-pic>+ Add PIC</button>';
    const list=box.querySelector('.rl-pics');s.pics.forEach(p=>list.append(picRow(p,links.get(JSON.stringify([s.name,p])))));
    if(focus)box.classList.add('is-new');sectionsBox.append(box);if(focus)box.querySelector('[data-section]').focus();};
  const addRow=(kind,item={code:'',title:'',note:''},focus=false)=>{const li=document.createElement('li');li.className='rl-row'+(kind==='ranks'?' is-rank':'');
    li.innerHTML=input('data-code',item.code,'Code',20,' placeholder="Code"')+input('data-title',item.title,'Name',120,' placeholder="Name"')
      +(kind==='ranks'?'<input data-note value="'+escapeHtml(item.note||'')+'" aria-label="Description" maxlength="200" placeholder="Description (optional)">':'')+tools;
    if(focus)li.classList.add('is-new');form.querySelector('[data-rl-list="'+kind+'"]').append(li);if(focus)li.querySelector('input').focus();};
  config.sections.forEach(s=>addSection(s));config.stops.forEach(s=>addRow('stops',s));config.ranks.forEach(r=>addRow('ranks',r));

  const counts=()=>{form.closest('#modalBody').querySelector('[data-rl-count="sections"]').textContent=sectionsBox.children.length;
    for(const kind of ['stops','ranks'])modalBody.querySelector('[data-rl-count="'+kind+'"]').textContent=form.querySelector('[data-rl-list="'+kind+'"]').children.length;};
  const show=key=>{modalBody.querySelectorAll('[data-rl-tab]').forEach(t=>{const on=t.dataset.rlTab===key;t.setAttribute('aria-selected',on);t.tabIndex=on?0:-1;});
    form.querySelectorAll('[data-rl-panel]').forEach(p=>p.hidden=p.dataset.rlPanel!==key);};
  modalBody.querySelector('.rl-tabs').addEventListener('click',e=>{const tab=e.target.closest('[data-rl-tab]');if(tab)show(tab.dataset.rlTab);});
  modalBody.querySelector('.rl-tabs').addEventListener('keydown',e=>{if(!['ArrowLeft','ArrowRight'].includes(e.key))return;const all=[...modalBody.querySelectorAll('[data-rl-tab]')];
    const next=all[(all.findIndex(t=>t.getAttribute('aria-selected')==='true')+(e.key==='ArrowRight'?1:all.length-1))%all.length];show(next.dataset.rlTab);next.focus();});
  form.addEventListener('click',e=>{
    const t=e.target.closest('button');if(!t)return;
    if(t.matches('[data-rl-add-section]'))addSection(undefined,true);
    else if(t.matches('[data-rl-add]'))addRow(t.dataset.rlAdd,undefined,true);
    else if(t.matches('[data-rl-add-pic]')){const row=picRow('',null);row.classList.add('is-new');t.previousElementSibling.append(row);row.querySelector('input').focus();}
    else if(t.matches('[data-rl-remove]')){const item=t.closest('.rl-pic,.rl-section,.rl-row');const list=item.parentElement;
      if(item.matches('.rl-pic')&&list.children.length===1)return genbaError(new Error('Each section needs at least one PIC. Remove the section instead.'),form);
      if(list.children.length===1)return genbaError(new Error('Keep at least one option in each list.'),form);item.remove();}
    else if(t.matches('[data-rl-move]')){const item=t.closest('.rl-section,.rl-row');const to=t.dataset.rlMove==='-1'?item.previousElementSibling:item.nextElementSibling?.nextElementSibling;
      if(t.dataset.rlMove==='-1'&&!to)return;if(t.dataset.rlMove==='1'&&!item.nextElementSibling)return;item.parentElement.insertBefore(item,to||null);t.focus();}
    counts();
  });
  counts();
  document.getElementById('genbaMasterCancel').onclick=closeModal;
  form.onsubmit=async e=>{e.preventDefault();
    const bad=[...form.querySelectorAll('input')].find(i=>!i.value.trim()&&i.required);
    if(bad){show(bad.closest('[data-rl-panel]').dataset.rlPanel);bad.focus();return genbaError(new Error('Fill in every name and code, or remove the empty row.'),form);}
    const button=form.querySelector('[type=submit]');button.disabled=true;
    const read=kind=>[...form.querySelectorAll('[data-rl-list="'+kind+'"] > li')].map(li=>({code:li.querySelector('[data-code]').value.trim(),title:li.querySelector('[data-title]').value.trim(),...(kind==='ranks'?{note:li.querySelector('[data-note]').value.trim()}:{})}));
    const sections=[...sectionsBox.children].map(box=>({name:box.querySelector('[data-section]').value.trim(),pics:[...box.querySelectorAll('.rl-pic')].map(li=>({name:li.querySelector('[data-pic]').value.trim(),account:Number(li.querySelector('[data-account]').value)||null}))}));
    try{
      const saved=await api('/api/red-tags/settings','PATCH',{revision:config.revision,stops:read('stops'),ranks:read('ranks'),
        sections:sections.map(s=>({name:s.name,pics:s.pics.map(p=>p.name)})),
        assignments:sections.flatMap(s=>s.pics.filter(p=>p.account).map(p=>({section:s.name,pic:p.name,user_id:p.account})))});
      genbaSettings=saved;closeModal();notify('Red tag lists saved.');
      if(currentRoute()==='red-tag-home')await loadFindingModuleHome('red-tag-home');else await refreshGenbaSource();
    }catch(error){genbaError(error,form);}finally{button.disabled=false;}
  };
}

async function genbaReadPhoto(file) {
  if(!['image/jpeg','image/png','image/webp'].includes(file.type)||file.size>30000000)throw new Error('Choose a JPEG, PNG or WebP photo up to 30 MB.');
  const original=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(new Error('Unable to read photo. Please choose it again.'));reader.readAsDataURL(file);});
  const photo=await new Promise((resolve,reject)=>{const img=new Image();img.onload=()=>resolve(img);img.onerror=()=>reject(new Error('This photo could not be opened. Try taking a new photo.'));img.src=original;});
  if(file.size<=2000000&&Math.max(photo.naturalWidth,photo.naturalHeight)<=1600)return original;
  const scale=Math.min(1,1600/Math.max(photo.naturalWidth,photo.naturalHeight));
  const canvas=document.createElement('canvas');canvas.width=Math.max(1,Math.round(photo.naturalWidth*scale));canvas.height=Math.max(1,Math.round(photo.naturalHeight*scale));
  const context=canvas.getContext('2d');context.fillStyle='#fff';context.fillRect(0,0,canvas.width,canvas.height);context.drawImage(photo,0,0,canvas.width,canvas.height);
  for(const quality of [0.88,0.75,0.6]){const result=canvas.toDataURL('image/jpeg',quality);if(result.length<=2666000)return result;}
  throw new Error('This photo is still too large. Try taking a closer photo.');
}

setInterval(()=>{if(genbaRouteActive()&&currentUser&&!document.hidden&&modalBackdrop.hidden)renderGenba(true);},15000);
