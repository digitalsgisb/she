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
const genbaStops = [
  ['STOP 1','Caught by Machine'],['STOP 2','Caught by heavy object'],
  ['STOP 3','Contact with Moving vehicle'],['STOP 4','Fall from different height level'],
  ['STOP 5','Electrocution'],['STOP 6','Fire, contact with sharp, hot object, etc.'],
  ['5S','Housekeeping (sort, set in order, shine)']
];
const genbaRanks = [
  ['A','Serious accident risk','May cause disability or permanent injury.'],
  ['B','Medical treatment risk','May cause injury requiring medical leave.'],
  ['C','Minor injury risk','Light injury or unsafe condition with low severity.'],
  ['5S','Housekeeping','A 5S issue with no direct injury risk.']
];
function genbaClassification(name,label,choices) {
  return `<label>${label}<select name="${name}" required><option value="">Choose ${name==='rank'?'a rank':'a STOP type'}</option>${choices.map(([value,title])=>`<option value="${value}">${value} — ${title}</option>`).join('')}</select><small class="field-hint" data-classification-hint="${name}">${name==='rank'?'Choose the level of injury risk.':'Choose the hazard category.'}</small></label>`;
}
function genbaError(error, target=content) {
  let box=target.querySelector('[data-genba-error]');
  if(!box){box=document.createElement('p');box.className='form-error';box.dataset.genbaError='';target.prepend(box);}
  box.textContent=error.message;box.hidden=false;
}
function genbaTable(rows){
  return SHEStats.recordsTable(rows.map(r=>({genbaId:r.id,title:r.section,reference:r.red_tag_id,date:r.finding_date,
    context:[r.machine,r.pic].filter(Boolean).join(' · '),description:r.hazard,status:r.status,
    photo_url:'/api/red-tags/'+r.id+'/photo',after_url:r.after_url,badge:r.imported?'From AppSheet':''})));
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
    const [config,result]=await Promise.all([api('/api/red-tags/settings'),api(genbaInbox()?'/api/red-tags?inbox=1':'/api/red-tags?view='+(moduleView()==='history'?'history':'active'))]);
    if(!genbaRouteActive()||currentRoute()!==route||location.hash!==hash||sequence!==genbaRenderSequence)return;
    content.querySelector('[data-genba-error]')?.remove();
    if(quiet&&JSON.stringify(result.findings)===JSON.stringify(genbaRows))return;
    genbaSettings=config;genbaRows=result.findings;
    const rows=genbaInbox()&&!genbaShowCompleted?genbaRows.filter(r=>!['Resolved','Closed'].includes(r.status)):genbaRows;
    const history=moduleView()==='history';
    const title=genbaInbox()?'Assigned to me':history?'History':'Findings';
    const lead=genbaInbox()?'Cases assigned to you as PIC.':history?'Every red tag, open and closed, newest first.':'Open and in-progress red tags from any date.';
    const action=genbaInbox()?'':history?(genbaCommittee()?'':'<a class="secondary-button" href="/api/red-tags/export?view=history" download>Export CSV</a>'):'<a class="primary-button" href="#/red-tag?new=1">+ New red tag</a>';
    renderSafetyModuleContent(`<div class="page inner-page"><div class="page-heading genba-compact-heading"><div><h1>${title}</h1><p>${lead}</p></div><div class="genba-heading-actions"><small class="genba-live-status" role="status">Live</small>${action}</div></div>${genbaInbox()?`<label class="genba-completed-toggle"><input id="genbaCompleted" type="checkbox" ${genbaShowCompleted?'checked':''}> Show completed</label>`:''}<div data-genba-records>${rows.length?genbaTable(rows):''}</div>${!rows.length?`<p class="category-empty">${genbaInbox()?'No cases assigned to you.':history?'No red tags yet.':'No open red tags. Everything is closed.'}</p>`:''}</div>`);
    SHEStats.bindEvidence(content.querySelector('[data-genba-records]'));
    document.getElementById('genbaCompleted')?.addEventListener('change',event=>{genbaShowCompleted=event.target.checked;renderGenba();});
    content.querySelectorAll('[data-genba-id]').forEach(button=>button.onclick=()=>genbaDetail(button.dataset.genbaId));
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
    for(const name of names){const control=form.elements.namedItem(name);panel.append(control.closest('label'));}
    if(i===1){const preview=document.getElementById('genbaPhotoPreview');panel.append(preview);const photoLabel=panel.querySelector('[name=photo]').closest('label');photoLabel.classList.add('committee-photo-input');photoLabel.childNodes[0].textContent='Hazard photo';const prompt=document.createElement('span');prompt.className='committee-photo-prompt';prompt.innerHTML=icon('camera',25)+'<strong>Take a photo or choose one</strong><span>A clear picture helps the PIC see the issue.</span>';photoLabel.insertBefore(prompt,panel.querySelector('[name=photo]'));}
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
    step=index;panels.forEach((panel,i)=>panel.hidden=i!==step);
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
  modalBody.innerHTML='<h2 id="modalTitle">New genba finding</h2><form id="genbaForm" class="genba-form stacked-form"><div class="genba-fields"><label>Date<input name="finding_date" type="date" value="'+genbaDate+'" required></label><label>Section<select name="section" id="genbaSection" required>'+config.sections.map(s=>'<option>'+escapeHtml(s.name)+'</option>').join('')+'</select></label><label>PIC<select name="pic" id="genbaPic" required></select><small id="genbaAssignmentHint" class="field-hint"></small></label>'+genbaField('machine','Machine / Equipment')+'</div><label>Hazard identified<textarea name="hazard" maxlength="4000" rows="3" required></textarea></label><label>Before picture<input name="photo" type="file" accept="image/jpeg,image/png,image/webp" required><small>Phone photos are resized automatically.</small></label><img id="genbaPhotoPreview" class="genba-preview" hidden alt="Selected before picture"><div class="genba-fields">'+genbaField('type_of_stop','Type of stop',100)+genbaField('rank','Rank',100)+'<label>Status<select name="status">'+(genbaManager()?['Open','In progress','Resolved','Closed']:['Open','In progress']).map(s=>'<option>'+s+'</option>').join('')+'</select></label><label>Issue by<input value="'+escapeHtml(currentUser.display_name)+'" readonly></label></div><label>Recommendation<textarea name="recommendation" maxlength="4000" rows="3" required></textarea></label><p class="form-error" data-genba-error hidden></p><div class="modal-actions"><button type="button" class="secondary-button" id="genbaCancel">Cancel</button><button class="primary-button" type="submit">Save finding</button></div></form>';
  modalBackdrop.hidden=false;
  const form=document.getElementById('genbaForm');
  for(const [name,label,choices] of [['type_of_stop','Type of stop',genbaStops],['rank','Rank',genbaRanks]]){
    form.elements.namedItem(name).closest('label').outerHTML=genbaClassification(name,label,choices);
    const select=form.elements.namedItem(name);
    select.onchange=()=>{const choice=choices.find(row=>row[0]===select.value);form.querySelector(`[data-classification-hint="${name}"]`).textContent=choice?choice.slice(1).join(' — '):(name==='rank'?'Choose the level of injury risk.':'Choose the hazard category.');};
  }
  const guide=genbaCommittee()?genbaFindingGuide(form):null;
  const section=form.elements.section, pic=form.elements.pic;
  const pics=()=>{pic.innerHTML=config.sections.find(s=>s.name===section.value).pics.map(p=>'<option>'+escapeHtml(p)+'</option>').join('');};
  const assignmentHint=()=>{const linked=config.assignments.some(a=>a.section===section.value&&a.pic===pic.value);document.getElementById('genbaAssignmentHint').textContent=linked?'This finding will appear in the assigned PIC account.':'PIC login not linked yet. Ask SHE to link this PIC to receive actions.';};
  section.onchange=()=>{pics();assignmentHint();};pic.onchange=assignmentHint;pics();assignmentHint();
  document.getElementById('genbaCancel').onclick=closeModal;
  let photo='', photoReady=Promise.resolve(), pending=null, photoSequence=0;
  form.elements.photo.onchange=()=>{
    const sequence=++photoSequence;photo='';const file=form.elements.photo.files[0];const preview=document.getElementById('genbaPhotoPreview');preview.hidden=true;
    photoReady=file?genbaReadPhoto(file).then(data=>{if(sequence===photoSequence){photo=data;preview.src=data;preview.hidden=false;if(guide){form.querySelector('.committee-photo-prompt strong').textContent='Photo added';form.querySelector('.committee-photo-prompt>span').textContent='Tap to choose a different photo.';}}}):Promise.resolve();
    photoReady.catch(error=>genbaError(error,form));
  };
  form.onsubmit=async e=>{
    e.preventDefault();if(guide&&!guide.ready())return;const button=form.querySelector('[type=submit]');button.disabled=true;
    try {
      await photoReady;if(!photo)throw new Error('Add a before picture.');
      const draft=Object.fromEntries(new FormData(form));delete draft.photo;
      draft.photo=photo;draft.settings_revision=config.revision;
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
    +'<label>Type of stop<select name="type_of_stop" required>'+choices(genbaStops,r.type_of_stop)+'</select></label>'
    +'<label>Rank<select name="rank" required>'+choices(genbaRanks,r.rank)+'</select></label></div>'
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

async function genbaDetail(id) {
  try {
    const route=currentRoute();const result=await api('/api/red-tags/'+id);if((!genbaRouteActive()&&!['red-tag-home','red-tag-dashboard','red-tag-monthly'].includes(currentRoute()))||currentRoute()!==route)return;const r=result.finding;
    const simplePIC=genbaInbox()&&!genbaManager();
    const canUpdate=(genbaManager()||r.user_id===currentUser.id||r.assigned_user_id===currentUser.id)&&(!simplePIC||!['Resolved','Closed'].includes(r.status));
    modalBody.innerHTML='<h2 id="modalTitle">'+escapeHtml(r.red_tag_id)+'</h2>'+(r.imported?'<p class="rt-source">'+RedTagTracker.stamp(r)+'<span>Imported from AppSheet'+(r.source?.synced_at?', last synced '+escapeHtml(new Date(r.source.synced_at*1000).toLocaleString('en-MY',{timeZone:'Asia/Kuala_Lumpur',day:'numeric',month:'short',year:'numeric',hour:'numeric',minute:'2-digit'})):'')+'. Changes made in AppSheet still update this tag.</span></p>':'')+'<img class="genba-detail-photo" src="/api/red-tags/'+r.id+'/photo" alt="Before picture"><dl class="genba-details">'+[['Date',r.finding_date],['Section',r.section],['Machine / Equipment',r.machine],['PIC',r.pic],['Type of stop',r.type_of_stop],['Rank',r.rank],['Status',r.status],['Issue by',r.issued_by],['Printed',r.printed_at?new Date(r.printed_at*1000).toLocaleDateString('en-MY',{timeZone:'Asia/Kuala_Lumpur',day:'numeric',month:'short',year:'numeric'})+(r.printed_by?' by '+r.printed_by:''):'Not yet']].map(([k,v])=>'<dt>'+k+'</dt><dd>'+escapeHtml(v)+'</dd>').join('')+'</dl><h3>Hazard identified</h3><p class="genba-text">'+escapeHtml(r.hazard)+'</p><h3>Recommendation</h3><p class="genba-text">'+escapeHtml(r.recommendation)+'</p><h3>Action history</h3>'+result.updates.map(u=>'<div class="genba-update"><strong>'+escapeHtml(u.actor)+' · '+escapeHtml(u.status)+'</strong><small>'+escapeHtml(new Date(u.created_at*1000).toLocaleString('en-MY',{timeZone:'Asia/Kuala_Lumpur'}))+'</small><p class="genba-text">'+escapeHtml(u.note)+'</p>'+(u.has_after_photo?'<a href="/api/red-tags/'+r.id+'/updates/'+u.id+'/photo" target="_blank" rel="noopener"><img class="genba-detail-photo" src="/api/red-tags/'+r.id+'/updates/'+u.id+'/photo" alt="After picture"></a>':'')+'</div>').join('')+(!result.updates.length?'<p>No action updates yet.</p>':'')+(canUpdate?'<form id="genbaUpdate" class="stacked-form"><label>Status<select name="status">'+(genbaManager()?['Open','In progress','Action taken · awaiting review','Resolved','Closed']:['Open','In progress','Closed']).map(s=>'<option '+(s===r.status?'selected':'')+'>'+s+'</option>').join('')+'</select></label><label>Action note<textarea name="note" maxlength="2000" rows="3" required></textarea></label><label>After picture<input name="after_photo" type="file" accept="image/jpeg,image/png,image/webp"><small>JPEG, PNG or WebP · up to 2 MB. Required when submitting an action for review.</small></label><p class="form-error" data-genba-error hidden></p><button type="submit" class="primary-button">Save action</button></form>':'')+'<div class="modal-actions genba-detail-actions"><button id="genbaDetailClose" class="secondary-button">Close</button></div>';
    mountFindingWorkOrder(modalBody,'red-tag',r.id,modalBody.querySelector('.genba-details'));
    if(simplePIC){
      const details=modalBody.querySelector('.genba-details');const disclosure=document.createElement('details');disclosure.className='genba-more-details';disclosure.innerHTML='<summary>Finding details</summary>';details.replaceWith(disclosure);disclosure.append(details);
      const actionForm=modalBody.querySelector('#genbaUpdate');
      if(actionForm){
        actionForm.classList.add('genba-pic-action');
        actionForm.innerHTML='<div class="genba-action-intro"><strong>Fixed it?</strong><p>Describe the fix and add an after photo to close this red tag.</p></div><input type="hidden" name="status" value="Closed"><label>What did you do?<textarea name="note" maxlength="2000" rows="3" placeholder="For example: Replaced the damaged machine guard." required></textarea></label><fieldset class="genba-photo-picker"><legend>After photo</legend><label class="genba-photo-choice">Take a photo<input name="after_photo" type="file" accept="image/jpeg,image/png,image/webp" capture="environment"></label><label class="genba-photo-choice">Choose from gallery<input name="after_gallery" type="file" accept="image/jpeg,image/png,image/webp"></label><small>Phone photos are resized automatically before sending.</small></fieldset><img class="genba-preview" data-after-preview hidden alt="Your after photo"><p class="form-error" data-genba-error hidden></p><button type="submit" class="primary-button">Close red tag</button><button type="submit" class="secondary-button" data-save-progress>Save progress for later</button>';
        actionForm.afterPhotoData='';actionForm.photoReady=Promise.resolve();let photoSequence=0;
        actionForm.draftKey='genba-action-draft:'+currentUser.id+':'+r.id;
        const saveDraft=()=>{try{localStorage.setItem(actionForm.draftKey,JSON.stringify({note:actionForm.elements.note.value,photo:actionForm.afterPhotoData}));}catch{ /* Keep the live composer usable when device storage is full. */ }};
        actionForm.elements.note.addEventListener('input',saveDraft);
        try{const draft=JSON.parse(localStorage.getItem(actionForm.draftKey)||'null');if(draft){actionForm.elements.note.value=draft.note||'';if(draft.photo){actionForm.afterPhotoData=draft.photo;const preview=actionForm.querySelector('[data-after-preview]');preview.src=draft.photo;preview.hidden=false;}}}catch{ /* Ignore an obsolete device draft. */ }
        actionForm.querySelectorAll('input[type=file]').forEach(input=>input.onchange=()=>{
          const sequence=++photoSequence;const file=input.files[0],preview=actionForm.querySelector('[data-after-preview]');
          actionForm.afterPhotoData='';preview.hidden=true;if(!file)return;
          actionForm.photoReady=genbaReadPhoto(file).then(data=>{if(sequence===photoSequence){actionForm.afterPhotoData=data;preview.src=data;preview.hidden=false;saveDraft();}});
          actionForm.photoReady.catch(error=>genbaError(error,actionForm));
        });
      }
    }
    modalBackdrop.hidden=false;
    document.getElementById('genbaDetailClose').onclick=closeModal;
    if(genbaManager()){
      document.getElementById('genbaDetailClose').insertAdjacentHTML('beforebegin','<button type="button" id="genbaDelete" class="genba-delete-button">Delete red tag</button><button type="button" id="genbaEdit" class="secondary-button">Edit details</button>');
      document.getElementById('genbaEdit').onclick=()=>genbaEditDetails(r);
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
      try{const data=Object.fromEntries(new FormData(form));if(e.submitter?.hasAttribute('data-save-progress'))data.status='In progress';const file=form.elements.after_photo.files[0];delete data.after_photo;delete data.after_gallery;if(simplePIC){await form.photoReady;if(form.afterPhotoData)data.after_photo=form.afterPhotoData;}else if(file)data.after_photo=await genbaReadPhoto(file);if(data.status==='Action taken · awaiting review'&&!data.after_photo)throw new Error('Add an after photo to send your completed action to SHE.');if(data.status==='Closed'&&!genbaManager()&&!data.after_photo)throw new Error('Add an after photo to close this red tag.');await api('/api/red-tags/'+r.id,'PATCH',{...data,revision:r.revision});if(simplePIC){try{localStorage.removeItem(form.draftKey);}catch{}}notify(data.status==='Closed'?'Red tag closed.':simplePIC?'Your action was saved.':'Action saved.');await genbaDetail(r.id);await refreshGenbaSource();}catch(error){genbaError(error,form);}finally{delete form.dataset.sending;form.querySelectorAll('[type=submit]').forEach(b=>b.disabled=false);button.textContent=originalLabel;}
    });
  }catch(error){genbaError(error);}
}
function genbaMaster() {
  modalBody.innerHTML='<h2 id="modalTitle">Sections &amp; PICs</h2><p>Separate PIC names with commas.</p><form id="genbaMasterForm" class="stacked-form"><div id="genbaMasterRows"></div><h3>PIC login accounts</h3><p>Link each PIC to the login account that receives its findings.</p><div id="genbaAssignments"></div><button id="genbaAddSection" type="button" class="secondary-button">+ Add section</button><p class="form-error" data-genba-error hidden></p><div class="modal-actions"><button id="genbaMasterCancel" type="button" class="secondary-button">Cancel</button><button type="submit" class="primary-button">Save list</button></div></form>';
  modalBackdrop.hidden=false;
  const rows=document.getElementById('genbaMasterRows');
  const assigned=document.getElementById('genbaAssignments');
  const links=new Map(genbaSettings.assignments.map(a=>[JSON.stringify([a.section,a.pic]),a.user_id]));
  const rebuild=()=>{
    assigned.querySelectorAll('select').forEach(s=>links.set(s.dataset.pair,Number(s.value)||null));assigned.innerHTML='';
    [...rows.children].forEach(r=>{const section=r.querySelector('[data-section]').value.trim();r.querySelector('[data-pics]').value.split(',').map(p=>p.trim()).filter(Boolean).forEach(pic=>{const key=JSON.stringify([section,pic]);const label=document.createElement('label');label.className='genba-assignment';label.textContent=section+' · '+pic;const select=document.createElement('select');select.dataset.pair=key;select.innerHTML='<option value="">Not linked yet</option>'+(genbaSettings.accounts||[]).map(a=>'<option value="'+a.id+'" '+(links.get(key)===a.id?'selected':'')+'>'+escapeHtml(a.name)+' (@'+escapeHtml(a.username)+')</option>').join('');label.append(select);assigned.append(label);});});
  };
  const add=(s={name:'',pics:[]})=>{const row=document.createElement('div');row.className='genba-master-row';row.innerHTML='<label>Section<input data-section maxlength="100" value="'+escapeHtml(s.name)+'" required></label><label>PIC names<input data-pics value="'+escapeHtml(s.pics.join(', '))+'" required></label><button type="button" class="secondary-button">Remove</button>';row.querySelector('button').onclick=()=>{row.remove();rebuild();};row.querySelectorAll('input').forEach(input=>input.addEventListener('change',rebuild));rows.append(row);};
  genbaSettings.sections.forEach(add);rebuild();
  document.getElementById('genbaAddSection').onclick=()=>{add();rebuild();};document.getElementById('genbaMasterCancel').onclick=closeModal;
  document.getElementById('genbaMasterForm').onsubmit=async e=>{e.preventDefault();const form=e.target,button=form.querySelector('[type=submit]');button.disabled=true;
    try{await api('/api/red-tags/settings','PATCH',{revision:genbaSettings.revision,assignments:[...assigned.querySelectorAll('select')].filter(s=>s.value).map(s=>({section:JSON.parse(s.dataset.pair)[0],pic:JSON.parse(s.dataset.pair)[1],user_id:Number(s.value)})),sections:[...rows.children].map(r=>({name:r.querySelector('[data-section]').value,pics:r.querySelector('[data-pics]').value.split(',').map(x=>x.trim()).filter(Boolean)}))});closeModal();notify('Section/PIC list saved.');if(currentRoute()==='red-tag-home')await loadFindingModuleHome('red-tag-home');else await refreshGenbaSource();}catch(error){genbaError(error,form);}finally{button.disabled=false;}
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
