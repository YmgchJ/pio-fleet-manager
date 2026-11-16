"""Current gain comparison: one recovered calibration shared by five gains."""
import copy, json, math, tempfile
from pathlib import Path
import yaml
import current_convergence_plan as base
import current_offset_plan as offset
from current_zopt_plan import ROOT, activate_preset

CAL_ID='current_kappa_calibration_v1'
LOCK_ID='current_kappa_plus150_v1'
RAW_ID='current_kappa_plus150_raw_v1'
RAW_PRESET='60mm_current_plus150_raw_all_kappas'
PLAN_IDS=(CAL_ID,LOCK_ID,RAW_ID)
GAINS=(1,2,5,10,20)
CAL_PRESET='60mm_current_kappa_calibration'
AUTO_PRESET='60mm_current_plus150_all_kappas'
LOCK_PRESETS=tuple(f'60mm_current_plus150_k{k}' for k in GAINS)+(AUTO_PRESET,)
PRESETS=(CAL_PRESET,*LOCK_PRESETS,RAW_PRESET)
CATALOG=ROOT/'fleet/current_kappa_convergence_60mm'


def documents(pid):
    if pid not in PRESETS:raise ValueError('未登録のκ比較条件です')
    if pid==RAW_PRESET:
        s,p=documents(AUTO_PRESET)
        s.update(name=pid,parameter_file=str((CATALOG/f'params_{pid}.yaml').relative_to(ROOT)))
        s['research_plan'].update(id=RAW_ID,preset_id=pid,current_preprocess='signed_mA_raw50hz_fixed_affine',logical_condition='60mm_Zopt10_plus150_kappa_raw')
        p['current_observer']['ma_samples']=1
        return s,p
    cal=pid==CAL_PRESET;auto=pid==AUTO_PRESET;k=0 if cal else 1 if auto else GAINS[LOCK_PRESETS.index(pid)]
    s,p=copy.deepcopy(base.documents(base.CAL_PRESETS[0] if cal else base.LOCK_PRESETS[0]))
    s.update(name=pid,kappa=k,parameter_file=str((CATALOG/f'params_{pid}.yaml').relative_to(ROOT)))
    p['kappa']=k;m=s['research_plan']
    m.update(id=CAL_ID if cal else LOCK_ID,preset_id=pid,batch='calibration' if cal else 'kappa_comparison',
        calibration_scope='one_recovered_calibration_shared_by_all_five_gains',
        logical_condition='60mm_Zopt10_plus150_kappa',kappa_grid=list(GAINS),
        z_name='Z_opt,10',z_fourier_order=4,P=math.pi,mount_angle_deg=0,freedom='central_vertical_rotation_1DOF')
    m.pop('randomization_seed',None)
    if not cal:
        schedule=list(GAINS) if auto else [k];count=len(schedule)
        ref=m['reference_initial_phase_rad']
        s.update(phase_differences_rad=[math.radians(150)]*count,phase_labels=[f'plus150_kappa_{v}' for v in schedule],
            trial_phase_offsets_rad={'12':[ref]*count,'13':[(ref+math.radians(150))%math.tau]*count})
        if auto:s['trial_kappas']=schedule
        m.update(initial_phase_degrees=[150]*count,display_delta_omega_rad_s=[0.]*count,expected_records_per_agent=3000*count,
            trial_kappas=schedule,autonomous_gain_sweep=auto,
            convergence_reference='zero_phase',secondary_convergence_reference='final_mean_60_120s',
            convergence_rule='First entry into0 +/-36deg maintained to trial end; times from actual feedback marker; nonconvergence retained.',
            evaluation=['zero36 settling','within2cycles','within10s','steady circular mean and SD','overshoot and re-entry'])
    return s,p


def estimate(directory):
    plan=json.loads((Path(directory)/'sequence_plan.json').read_text())['plan']
    validate(plan)
    ref=offset.estimate(directory,plan_id=CAL_ID,base_preset='60mm_mean_calibration')
    ref.update(calibration_preset=CAL_PRESET)
    return ref


def calibrations(experiments_dir=offset.EXPERIMENTS):
    result=[]
    for path in Path(experiments_dir).glob('sequence_*/sequence_plan.json'):
        try:
            plan=json.loads(path.read_text())['plan']
            if plan['research_plan']['id']!=CAL_ID:continue
            status=json.loads(path.with_name('sequence_status.json').read_text())
            if status['status']!='completed':continue
            ref=estimate(path.parent)
            result.append(dict(session_id=ref['session_id'],sequence_dir=str(path.parent),completed_at=status['completed_at'],agents=ref['agents']))
        except (ValueError,KeyError,OSError,TypeError,IndexError):continue
    return sorted(result,key=lambda r:r['completed_at'],reverse=True)


def with_calibration(pid,ref):
    s,p=documents(pid)
    if pid==CAL_PRESET:return s,p
    for aid,a in ref['agents'].items():p['current_observer']['by_agent'][aid]['center_mA']=a['corrected_center_mA']
    p['current_observer']['session_offset_calibration']=copy.deepcopy(ref)
    s['research_plan']['offset_calibration_session']=ref['session_id']
    return s,p


def prepare(pid,sequence_path,params_path,backup_root,session_id=None,experiments_dir=offset.EXPERIMENTS):
    s,p=documents(pid);ref=None
    if pid!=CAL_PRESET:
        matches=[c for c in calibrations(experiments_dir) if c['session_id']==session_id]
        if len(matches)!=1:raise ValueError('κ比較専用の補正60秒を両機回収し、同じ補正ログを選択してください')
        ref=estimate(matches[0]['sequence_dir']);s,p=with_calibration(pid,ref)
    with tempfile.TemporaryDirectory() as tmp:
        cat=Path(tmp);name='60mm_mean_zopt_base7'
        for stem,value in [(name,s),('params_'+name,p)]:
            (cat/f'{stem}.yaml').write_text(yaml.safe_dump(value,allow_unicode=True,sort_keys=False))
        backup=activate_preset(name,sequence_path,params_path,backup_root,catalog=cat)
    return backup,ref


def validate(plan):
    m=plan.get('research_plan',{})
    if m.get('id') not in PLAN_IDS:return
    pid=m.get('preset_id');s,p=documents(pid);cal=pid==CAL_PRESET
    actual=plan['sync_params_snapshot']
    if not cal:
        ref=actual.get('current_observer',{}).get('session_offset_calibration')
        if not ref or ref.get('session_id')!=m.get('offset_calibration_session'):raise ValueError('κ全体で共有する固定中心の出典がありません')
        if estimate(ref['sequence_dir'])!=ref:raise ValueError('補正値・元ログ・係数ハッシュが変更されています')
        s,p=with_calibration(pid,ref)
    if m!=s['research_plan']:raise ValueError('κ比較の出典・条件・評価指標が不一致です')
    for key in ['experiment_mode','sequence_type','paddle','current_only','feedback_source','trial_duration_ms',
                'feedback_start_ms','sequence_log_hz','analysis_window_start_s','analysis_window_end_s','first_start_delay_ms',
                'inter_trial_pause_ms','kappa','trial_phase_offsets_rad','trial_kappas']:
        if plan.get(key)!=s.get(key):raise ValueError('κ比較条件が不一致: '+key)
    if plan['phase_labels']!=s['delta_omega_labels' if cal else 'phase_labels']:raise ValueError('試行ラベルが不一致です')
    for key in ['feedback_tau','center','amplitude','z_mode','zopt_profile','zsin_profile','prc_n','kappa','kappa_init',
                'current_only','feedback_source','current_observer']+[f'prc_{v}{n}' for n in range(5) for v in ['a','b']]:
        if actual.get(key,0)!=p.get(key,0):raise ValueError('電流Z・固定正規化が不一致: '+key)
    if {str(k):v for k,v in actual['omega_by_agent'].items()}!={str(k):v for k,v in p['omega_by_agent'].items()}:raise ValueError('ωが不一致です')
    if plan['agent_ids']!=[12,13]:raise ValueError('実験ペアが不一致です')
    if cal and (len(plan['phase_labels'])!=1 or abs(plan['partner_omegas_rad'][0]-2.9*math.pi)>1e-6):raise ValueError('補正測定はω2=2.9πの1試行です')


def completed(experiments_dir=offset.EXPERIMENTS):
    result=[]
    for path in Path(experiments_dir).glob('sequence_*/sequence_plan.json'):
        try:
            plan=json.loads(path.read_text())['plan'];m=plan['research_plan']
            if m['id'] not in (LOCK_ID,RAW_ID):continue
            status=json.loads(path.with_name('sequence_status.json').read_text())
            if status['status']!='completed':continue
            for aid in [12,13]:
                ack=[e for e in status['event_log'] if e.get('agent_id')==aid and e.get('event')=='UPLOAD_DONE'][-1]
                end=status['final_upload']['log_end'][str(aid)]
                if not end['ok'] or ack['records']!=end['records'] or ack['interaction_path']!=('current_50hz_raw_fixed_affine' if m['id']==RAW_ID else 'current_50hz_ma5_fixed_affine'):raise ValueError('回収内容不一致')
            if not Path(status['final_upload']['merged_csv']).is_file():continue
            result.append(dict(preprocess='raw' if m['id']==RAW_ID else 'MA5',kappa=plan['kappa'],kappas=plan.get('trial_kappas',[plan['kappa']]),session_id=status['final_upload']['session_id'],calibration_session=m['offset_calibration_session']))
        except (ValueError,KeyError,OSError,TypeError,IndexError):continue
    return result


def export():
    CATALOG.mkdir(exist_ok=True)
    for pid in PRESETS:
        s,p=documents(pid)
        for stem,value in [(pid,s),('params_'+pid,p)]:
            (CATALOG/f'{stem}.yaml').write_text(yaml.safe_dump(value,allow_unicode=True,sort_keys=False))

if __name__=='__main__':export()
