let flexGainPending=false,flexGainSignature='';
async function loadFlexKappaPlan(){
 const panel=document.getElementById('flex-kappa-presets');if(!panel)return;
 try{
  const response=await fetch('/api/experiment/flex-kappa-plan',{cache:'no-store'});
  if(!response.ok)throw new Error(await readApiError(response));
  const data=await response.json(),active=data.active?.id==='flex_kappa_plus150_rolling_v1';
  const signature=JSON.stringify([active,data.busy,data.preview_only,flexGainPending,data.completed]);
  if(signature!==flexGainSignature){
   panel.replaceChildren();const b=document.createElement('button');b.className='btn btn-outline';b.style.margin='.3rem';
   b.textContent='κ1→2→5→10→20：全5試行';b.disabled=flexGainPending||data.busy||data.preview_only;
   b.classList.toggle('paddle-selected',active);b.setAttribute('aria-pressed',String(active));b.onclick=selectFlexKappaPreset;panel.append(b);
   const done=document.createElement('p');done.textContent='両機回収済み：'+(data.completed.map(c=>c.session_id).join('、')||'なし');panel.append(done);flexGainSignature=signature;
  }
  document.getElementById('flex-kappa-active').textContent=active?'選択中：曲げκ1→2→5→10→20 / ＋150° / 全5試行':'曲げκ比較：未選択';
  const ready=document.getElementById('flex-kappa-ready');ready.textContent=active?(data.ready?'✓ '+data.readiness:'曲げ用FW・試行別κ・パラメータの読戻し待ち'):'';
  ready.title=active?data.readiness.replaceAll('ID 12','機体1').replaceAll('ID 13','機体2'):'';
 }catch(error){document.getElementById('flex-kappa-ready').textContent=error.message;}
}
async function selectFlexKappaPreset(){
 if(flexGainPending)return;flexGainPending=true;
 try{
  const response=await fetch('/api/experiment/flex-kappa-plan/select',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({preset_id:'60mm_flex_plus150_all_kappas'})});
  if(!response.ok)throw new Error(await readApiError(response));
  for(const fn of [typeof refreshFirmwareUploadProfile==='function'?refreshFirmwareUploadProfile:null,typeof loadExperimentConfig==='function'?loadExperimentConfig:null,typeof loadPhaseSequenceStatus==='function'?loadPhaseSequenceStatus:null,typeof loadPaddlePlan==='function'?loadPaddlePlan:null])if(fn)await fn();
 }catch(error){alert(error.message);}finally{flexGainPending=false;await loadFlexKappaPlan();}
}
document.addEventListener('DOMContentLoaded',()=>{loadFlexKappaPlan();setInterval(loadFlexKappaPlan,5000);});
