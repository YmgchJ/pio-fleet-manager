let flexRollingPending=false,flexRollingSignature='';
async function loadFlexRollingConvergencePlan(){
 const panel=document.getElementById('flex-rolling-convergence-presets');if(!panel)return;
 try{
  const response=await fetch('/api/experiment/flex-rolling-convergence-plan',{cache:'no-store'});
  if(!response.ok)throw new Error(await readApiError(response));
  const data=await response.json(),signature=JSON.stringify([data.presets,data.completed,data.busy,data.preview_only,data.active?.preset_id,flexRollingPending]);
  if(signature!==flexRollingSignature){panel.replaceChildren();data.presets.forEach((pid,index)=>{
   const button=document.createElement('button');button.className='btn btn-outline';button.style.margin='0.3rem';
   button.textContent=`セット${index+1}：6試行${data.completed.some(v=>v.preset_id===pid)?'（回収済み）':''}`;
   button.disabled=flexRollingPending||data.busy||data.preview_only;
   button.classList.toggle('paddle-selected',data.active?.preset_id===pid);button.setAttribute('aria-pressed',String(data.active?.preset_id===pid));
   button.onclick=()=>selectFlexRollingConvergencePreset(pid);panel.append(button);
  });flexRollingSignature=signature;}
  const active=data.active?.id==='flex_convergence_60mm_rolling_v1';
  if(active){const b=document.getElementById('btn-global-start');b.disabled=true;b.textContent='開始は「自動シーケンス開始」';}
  document.getElementById('flex-rolling-convergence-active').textContent=active?`選択中：移動正規化 セット${data.active.block} / 6試行`:'移動正規化：未選択';
  document.getElementById('flex-rolling-convergence-ready').textContent=active?(data.ready?'✓ ':'')+data.readiness.replaceAll('ID 12','機体1').replaceAll('ID 13','機体2'):'';
 }catch(error){document.getElementById('flex-rolling-convergence-ready').textContent=error.message;}
}
async function selectFlexRollingConvergencePreset(pid){
 if(flexRollingPending)return;flexRollingPending=true;
 try{
  const response=await fetch('/api/experiment/flex-rolling-convergence-plan/select',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({preset_id:pid})});
  if(!response.ok)throw new Error(await readApiError(response));
  for(const fn of [typeof refreshFirmwareUploadProfile==='function'?refreshFirmwareUploadProfile:null,typeof loadExperimentConfig==='function'?loadExperimentConfig:null,typeof loadPhaseSequenceStatus==='function'?loadPhaseSequenceStatus:null,typeof loadPaddlePlan==='function'?loadPaddlePlan:null])if(fn)await fn();
 }catch(error){alert(error.message);}finally{flexRollingPending=false;await loadFlexRollingConvergencePlan();}
}
document.addEventListener('DOMContentLoaded',()=>{loadFlexRollingConvergencePlan();setInterval(loadFlexRollingConvergencePlan,5000);});
