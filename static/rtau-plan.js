// Explicit operator actions only: select writes files; apply configures stopped robots.
let rtauPending=false, rtauSignature='';
async function loadRtauPlan(){
 const panel=document.getElementById('rtau-presets');if(!panel)return;
 try{
  const res=await fetch('/api/experiment/rtau-plan',{cache:'no-store'});
  if(!res.ok)throw new Error(await readApiError(res));
  const data=await res.json(),sig=JSON.stringify(data);
  if(sig!==rtauSignature){
   const previous={};for(const e of panel.querySelectorAll('select'))previous[e.dataset.kind]=e.value;
   panel.replaceChildren();
   for(const kind of ['A','C']){
    const row=document.createElement('p');
    const select=document.createElement('select');select.dataset.kind=kind;select.setAttribute('aria-label',kind+'用の校正ログ');
    const empty=document.createElement('option');empty.value='';empty.textContent=kind+'校正ログ';select.append(empty);
    data.calibrations.filter(x=>x.kind===kind&&x.valid!==false).forEach((cal,i)=>{const o=document.createElement('option');o.value=cal.session_id;o.textContent=(i===0?'【最新】':'')+cal.session_id;select.append(o);});
    select.value=previous[kind]||((data.active?.kind===kind)?data.active.calibration_session:'')||'';
    const button=(text,pid,needsCal)=>{const b=document.createElement('button');b.className='btn btn-outline';b.textContent=text;b.style.marginRight='.4rem';
     const update=()=>{b.disabled=rtauPending||data.busy||(needsCal&&!select.value);};select.addEventListener('change',update);update();
     b.onclick=()=>rtauAction('select',{preset_id:pid,calibration_session:needsCal?select.value:null});return b;};
    const cal=kind!=='A';   // A uses no current: no calibration
    if(cal)row.append(button(kind+' 校正',kind+'_calibration',false),select);else{const l=document.createElement('span');l.textContent='A（校正なし） ';row.append(l);}
    row.append(button('τ 10試行',kind+'_tau10',cal),button('ロック7',kind+'_lock_base7',cal),button('ロック6',kind+'_lock_extra6',cal));
    panel.append(row);
   }
   const ident=document.createElement('p');const ib=document.createElement('button');ib.className='btn btn-outline';ib.textContent='同定 140 s×3（κ0）';
   ib.disabled=rtauPending||data.busy;ib.onclick=()=>rtauAction('select',{preset_id:'ident_x3',calibration_session:null});ident.append(ib);panel.append(ident);
   const apply=document.createElement('button');apply.className='btn btn-primary';apply.textContent='校正値・制御則を適用';
   apply.disabled=rtauPending||data.busy||!['rtau60_tau_v1','rtau60_lock_v1'].includes(data.active?.id);
   apply.onclick=()=>rtauAction('apply');panel.append(apply);rtauSignature=sig;
  }
  document.getElementById('rtau-active').textContent=data.active?.id?.startsWith('rtau60_')?'選択中：'+data.active.preset_id:'未選択';
  document.getElementById('rtau-ready').textContent=(data.ready?'✓ ':'')+data.readiness;
 }catch(e){document.getElementById('rtau-ready').textContent=e.message;}
}
async function rtauAction(action,body){
 if(rtauPending)return;rtauPending=true;
 try{
  const res=await fetch('/api/experiment/rtau-plan/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
  if(!res.ok)throw new Error(await readApiError(res));
  for(const fn of [typeof refreshFirmwareUploadProfile==='function'?refreshFirmwareUploadProfile:null,typeof loadExperimentConfig==='function'?loadExperimentConfig:null,typeof loadPhaseSequenceStatus==='function'?loadPhaseSequenceStatus:null])if(fn)await fn();
 }catch(e){alert(e.message);}finally{rtauPending=false;rtauSignature='';await loadRtauPlan();}
}
document.addEventListener('DOMContentLoaded',()=>{loadRtauPlan();setInterval(loadRtauPlan,5000);});
