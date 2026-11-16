let flexConvergencePending=false,flexConvergenceSignature='';
async function loadFlexConvergencePlan(){
 const panel=document.getElementById('flex-convergence-presets');if(!panel)return;
 try{
  const response=await fetch('/api/experiment/flex-convergence-plan',{cache:'no-store'});
  if(!response.ok)throw new Error(await readApiError(response));
  const data=await response.json(),signature=JSON.stringify([data.presets,data.completed,data.busy,data.preview_only,data.active?.preset_id,flexConvergencePending]);
  if(signature!==flexConvergenceSignature){panel.replaceChildren();data.presets.forEach((pid,index)=>{
   const button=document.createElement('button');button.className='btn btn-outline';button.style.margin='0.3rem';
   const done=data.completed.some(v=>v.preset_id===pid);button.textContent=`セット${index+1}：6試行${done?'（回収済み）':''}`;
   button.disabled=flexConvergencePending||data.busy||data.preview_only;
   button.classList.toggle('paddle-selected',data.active?.preset_id===pid);
   button.setAttribute('aria-pressed',String(data.active?.preset_id===pid));
   button.onclick=()=>selectFlexConvergencePreset(pid);panel.append(button);
  });flexConvergenceSignature=signature;}
  const active=data.active?.id==='flex_convergence_60mm_fixed_v1';
  if(active){const startAll=document.getElementById('btn-global-start');startAll.disabled=true;startAll.textContent='開始は「自動シーケンス開始」';}
  document.getElementById('flex-convergence-active').textContent=active?`選択中：セット${data.active.block} / 6試行`:'曲げ収束実験：未選択';
  document.getElementById('flex-convergence-ready').textContent=active?(data.ready?'✓ ':'')+data.readiness.replaceAll('ID 12','機体1').replaceAll('ID 13','機体2'):'';
 }catch(error){document.getElementById('flex-convergence-ready').textContent=error.message;}
}
async function selectFlexConvergencePreset(presetId){
 if(flexConvergencePending)return;flexConvergencePending=true;
 try{
  const response=await fetch('/api/experiment/flex-convergence-plan/select',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({preset_id:presetId})});
  if(!response.ok)throw new Error(await readApiError(response));
  for(const fn of [typeof refreshFirmwareUploadProfile==='function'?refreshFirmwareUploadProfile:null,typeof loadExperimentConfig==='function'?loadExperimentConfig:null,typeof loadPhaseSequenceStatus==='function'?loadPhaseSequenceStatus:null,typeof loadPaddlePlan==='function'?loadPaddlePlan:null])if(fn)await fn();
 }catch(error){alert(error.message);}finally{flexConvergencePending=false;await loadFlexConvergencePlan();}
}
document.addEventListener('DOMContentLoaded',()=>{loadFlexConvergencePlan();setInterval(loadFlexConvergencePlan,5000);});
