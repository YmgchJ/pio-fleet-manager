let currentKappaPending=false,currentKappaSignature='';
async function loadCurrentKappaPlan(){
 const panel=document.getElementById('current-kappa-presets');if(!panel)return;
 try{
  const response=await fetch('/api/experiment/current-kappa-plan',{cache:'no-store'});
  if(!response.ok)throw new Error(await readApiError(response));
  const data=await response.json();
  const old=panel.querySelector('select')?.value;
  const signature=JSON.stringify([data.active,data.calibrations,data.completed,data.busy,data.preview_only,currentKappaPending]);
  if(signature!==currentKappaSignature){
   panel.replaceChildren();const select=document.createElement('select');select.setAttribute('aria-label','κ全体で共用する補正ログ');
   const placeholder=document.createElement('option');placeholder.value='';placeholder.textContent='κ比較用の補正ログを選択';select.append(placeholder);
   for(const c of data.calibrations){const o=document.createElement('option');o.value=c.session_id;o.textContent=`${c.completed_at} / ${c.session_id}`;select.append(o);}
   const activeSession=data.active?.offset_calibration_session;
   if(data.calibrations.some(c=>c.session_id===activeSession))select.value=activeSession;
   else if(data.calibrations.some(c=>c.session_id===old))select.value=old;
   else if(data.calibrations.length)select.value=data.calibrations[0].session_id;
   const button=(text,pid,requiresCal)=>{const b=document.createElement('button');b.className='btn btn-outline';b.style.margin='.3rem';
    b.textContent=text;b.dataset.needsCalibration=String(requiresCal);b.disabled=currentKappaPending||data.busy||data.preview_only||(requiresCal&&!select.value);
    b.classList.toggle('paddle-selected',data.active?.preset_id===pid);b.setAttribute('aria-pressed',String(data.active?.preset_id===pid));
    b.onclick=()=>selectCurrentKappaPreset(pid,requiresCal?select.value:null);panel.append(b);};
   button('① 中心補正60秒','60mm_current_kappa_calibration',false);panel.append(select);
   const note=document.createElement('p');panel.append(note);
   button('② κ1→2→5→10→20：全5試行','60mm_current_plus150_all_kappas',true);
   button('③ MAなし：κ1→2→5→10→20・全5試行','60mm_current_plus150_raw_all_kappas',true);
   const done=document.createElement('p');panel.append(done);
   const update=()=>{const c=data.calibrations.find(c=>c.session_id===select.value);
    note.textContent=c?`固定中心：機体1 ${c.agents['12'].corrected_center_mA.toFixed(2)} / 機体2 ${c.agents['13'].corrected_center_mA.toFixed(2)} mA`:'補正ログ未回収';
    panel.querySelectorAll('button[data-needs-calibration="true"]').forEach(b=>b.disabled=currentKappaPending||data.busy||data.preview_only||!select.value);
    done.textContent='両機回収済み：'+(data.completed.filter(c=>c.calibration_session===select.value).map(c=>`${c.preprocess||'MA5'} κ${(c.kappas||[c.kappa]).join('→')} (${c.session_id})`).join('、')||'なし');};select.onchange=update;update();
   select.disabled=currentKappaPending||data.busy||data.preview_only||!data.calibrations.length;currentKappaSignature=signature;
  }
  const active=['current_kappa_calibration_v1','current_kappa_plus150_v1','current_kappa_plus150_raw_v1'].includes(data.active?.id);
  document.getElementById('current-kappa-active').textContent=active?(data.active.id==='current_kappa_plus150_raw_v1'?'選択中：MAなし / κ1→2→5→10→20 / ＋150° / 全5試行':data.active.id==='current_kappa_calibration_v1'?'選択中：κ比較用・中心補正60秒':data.active.preset_id==='60mm_current_plus150_all_kappas'?'選択中：κ1→2→5→10→20 / ＋150° / 全5試行':`選択中：κ＝${data.active.preset_id.split('_k').pop()} / ＋150° / 1試行`):'κ比較：未選択';
  const ready=document.getElementById('current-kappa-ready');
  ready.textContent=active?(data.ready?'✓ '+data.readiness:'電流用FW・接続・パラメータの読戻し待ち'):'';
  ready.title=active?data.readiness.replaceAll('ID 12','機体1').replaceAll('ID 13','機体2'):'';
 }catch(error){document.getElementById('current-kappa-ready').textContent=error.message;}
}
async function selectCurrentKappaPreset(pid,sid){
 if(currentKappaPending)return;currentKappaPending=true;
 try{const response=await fetch('/api/experiment/current-kappa-plan/select',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({preset_id:pid,calibration_session:sid})});
  if(!response.ok)throw new Error(await readApiError(response));
  for(const fn of [typeof refreshFirmwareUploadProfile==='function'?refreshFirmwareUploadProfile:null,typeof loadExperimentConfig==='function'?loadExperimentConfig:null,typeof loadPhaseSequenceStatus==='function'?loadPhaseSequenceStatus:null,typeof loadPaddlePlan==='function'?loadPaddlePlan:null])if(fn)await fn();
 }catch(error){alert(error.message);}finally{currentKappaPending=false;await loadCurrentKappaPlan();}
}
document.addEventListener('DOMContentLoaded',()=>{loadCurrentKappaPlan();setInterval(loadCurrentKappaPlan,5000);});
