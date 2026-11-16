"""Five-gain autonomous flex sequence; preserve the validated rolling observer/Z."""
import copy,json,tempfile
from pathlib import Path
import yaml
import flex_rolling_convergence_plan as rolling
from flex_hw_kappa1_plan import activate_preset

ROOT=rolling.ROOT
PLAN_ID='flex_kappa_plus150_rolling_v1'
PRESET='60mm_flex_plus150_all_kappas'
GAINS=(1,2,5,10,20)
CATALOG=ROOT/'fleet/flex_kappa_convergence_60mm'


def documents(pid=PRESET):
    if pid!=PRESET:raise ValueError('未登録の曲げκ比較条件です')
    s,p=copy.deepcopy(rolling.documents(rolling.PRESETS[0]));ref=s['research_plan']['reference_initial_phase_rad']
    import math
    s.update(name=pid,parameter_file=str((CATALOG/f'params_{pid}.yaml').relative_to(ROOT)),
        trial_kappas=list(GAINS),phase_labels=[f'plus150_kappa_{k}' for k in GAINS],
        phase_differences_rad=[math.radians(150)]*5,
        trial_phase_offsets_rad={'12':[ref]*5,'13':[(ref+math.radians(150))%math.tau]*5})
    m=s['research_plan'];m.pop('randomization_seed',None)
    m.update(id=PLAN_ID,preset_id=pid,initial_phase_degrees=[150]*5,display_delta_omega_rad_s=[0.]*5,
        trial_kappas=list(GAINS),autonomous_gain_sweep=True,expected_records_per_agent=15000,
        gain_comparison='Same drive/timing/initial phase/gain schedule as current kappa sweep. Flex rolling+clip and single-trial Fourier10 Z retained; current uses MA5 fixed-affine and mean-S Fourier4 Z. Equal kappa/power does not imply equal realized correction gain.')
    return s,p


def prepare(pid,sequence_path,params_path,backup_root):
    s,p=documents(pid)
    with tempfile.TemporaryDirectory() as td:
        cat=Path(td);name='60mm_zopt'
        for stem,value in [(name,s),('params_'+name,p)]:
            (cat/f'{stem}.yaml').write_text(yaml.safe_dump(value,allow_unicode=True,sort_keys=False))
        return activate_preset(name,sequence_path,params_path,backup_root,catalog=cat)


def validate(plan):
    meta=plan.get('research_plan',{})
    if meta.get('id')!=PLAN_ID:return
    s,p=documents(meta.get('preset_id'))
    if meta!=s['research_plan']:raise ValueError('曲げκ比較の出典・条件が不一致です')
    for k in ['experiment_mode','sequence_type','paddle','current_only','feedback_source','trial_duration_ms',
              'feedback_start_ms','sequence_log_hz','analysis_window_start_s','analysis_window_end_s',
              'first_start_delay_ms','inter_trial_pause_ms','kappa','trial_kappas','phase_labels','trial_phase_offsets_rad']:
        if plan.get(k)!=s.get(k):raise ValueError('曲げκ比較条件が不一致: '+k)
    a=plan['sync_params_snapshot']
    for k in ['current_only','feedback_source','z_mode','zopt_profile','kappa','kappa_init','center','amplitude','feedback_tau','prc_n','flex_observer']+[f'prc_{v}{n}' for n in range(11) for v in ['a','b']]:
        if a.get(k,0)!=p.get(k,0):raise ValueError('曲げZまたは正規化が不一致: '+k)
    if {str(k):v for k,v in a['omega_by_agent'].items()}!={str(k):v for k,v in p['omega_by_agent'].items()}:raise ValueError('周波数が不一致です')
    if plan['agent_ids']!=[12,13]:raise ValueError('実験ペアが不一致です')


def completed(experiments_dir):
    result=[]
    for path in Path(experiments_dir).glob('sequence_*/sequence_plan.json'):
        try:
            plan=json.loads(path.read_text())['plan']
            if plan['research_plan']['id']!=PLAN_ID:continue
            status=json.loads(path.with_name('sequence_status.json').read_text())
            if status['status']!='completed':continue
            from flex_convergence_analysis import analyze
            analyze(path.parent,write=False)
            result.append(dict(session_id=status['final_upload']['session_id'],kappas=plan['trial_kappas']))
        except (OSError,ValueError,KeyError,TypeError,IndexError):continue
    return result


if __name__=='__main__':
    CATALOG.mkdir(exist_ok=True)
    s,p=documents()
    for stem,value in [(PRESET,s),('params_'+PRESET,p)]:
        (CATALOG/f'{stem}.yaml').write_text(yaml.safe_dump(value,allow_unicode=True,sort_keys=False))
