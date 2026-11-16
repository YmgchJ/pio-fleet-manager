"""Nishikawa-style rolling flex normalization; archived current-matched timing.

The user's2026-11-03 instruction authorizes rolling normalization for FLEX only.
Current MA5/fixed-affine experiments and the earlier fixed-flex logs are retained.
"""
from pathlib import Path
import copy,json,math,tempfile,time
import yaml
import flex_convergence_plan as fixed
from flex_hw_kappa1_plan import activate_preset as activate_catalog

ROOT=fixed.ROOT
PLAN_ID='flex_convergence_60mm_rolling_v1'
PRESETS=tuple(f'60mm_flex_rolling_initial_set{i}' for i in range(1,6))
CATALOG=ROOT/'fleet/flex_rolling_convergence_60mm'
PROFILE_ID='flex_hw_60mm_zopt1_rolling_Ppi'
PROFILE=ROOT/f'fleet/zopt_profiles/{PROFILE_ID}.yaml'
PATH='flex_500hz_1000sample_p10_p90_clip'
CURRENT_MANIFEST=ROOT/'reports/impulsive_interaction/20261102_current_initial_phase_60mm_five_sets/manifest.json'


def power(p,rounding=False):
    def v(key):return float(f'{float(p.get(key,0)):.6f}') if rounding else float(p.get(key,0))
    return 2*math.pi*v('prc_a0')**2+math.pi*sum(v(f'prc_{b}{n}')**2 for n in range(1,11) for b in ['a','b'])


def create_profile():
    profile=yaml.safe_load(fixed.PROFILE.read_text());old=power(profile);factor=math.sqrt(math.pi/old)
    for n in range(11):
        for v in ['a','b']:profile[f'prc_{v}{n}']=float(profile.get(f'prc_{v}{n}',0))*factor
    profile.update(profile_id=PROFILE_ID,source_profile='flex_hw_60mm_zopt',source_profile_sha256=fixed.digest(fixed.PROFILE),
        power_rescale_factor=factor,power_before=old,power_after=power(profile),power_after_6decimal_payload=power(profile,True),
        normalization_note='Preserve existing single-trial M10 waveform shape; common coefficient rescaling only, no S refit or new optimum claim. Runtime rolling normalization matches historical flex control, while source S used fitted-surface min/max.')
    assert abs(power(profile)-math.pi)<1e-12 and abs(power(profile,True)-math.pi)<1e-5
    PROFILE.write_text(yaml.safe_dump(profile,allow_unicode=True,sort_keys=False))


def documents(pid):
    if pid not in PRESETS:raise ValueError('未登録の曲げ移動正規化条件です')
    block=PRESETS.index(pid)+1;seq,p=fixed.documents(fixed.PRESETS[block-1]);seq,p=copy.deepcopy(seq),copy.deepcopy(p)
    entry=next(r for r in json.loads(CURRENT_MANIFEST.read_text())['sequences'] if r['block']==block)
    reference=ROOT/'fleet_manager/data/experiments'/entry['sequence']/'sequence_plan.json'
    current=json.loads(reference.read_text())['plan'];cp=current['sync_params_snapshot']
    assert current['kappa']==1 and cp['kappa_init']==0
    assert all(abs(float(v)-3*math.pi)<1e-9 for v in cp['omega_by_agent'].values())
    for key in ['trial_duration_ms','feedback_start_ms','sequence_log_hz','first_start_delay_ms','inter_trial_pause_ms',
                'analysis_window_start_s','analysis_window_end_s','trial_phase_offsets_rad','phase_labels']:
        seq[key]=copy.deepcopy(current[key])
    for key in ['center','amplitude','feedback_tau','kappa','kappa_init','omega_by_agent']:
        p[key]=copy.deepcopy(cp[key])
    p['omega_by_agent']={int(k):v for k,v in p['omega_by_agent'].items()}
    profile=yaml.safe_load(PROFILE.read_text())
    if profile['source_profile_sha256']!=fixed.digest(fixed.PROFILE) or abs(power(profile,True)-math.pi)>1e-5:
        raise ValueError('単一試行Zの出典または送信後の二乗積分が不一致です')
    p['zopt_profile']=PROFILE_ID;p['zsin_profile']=PROFILE_ID
    for n in range(11):
        for v in ['a','b']:p[f'prc_{v}{n}']=profile[f'prc_{v}{n}']
    p['flex_observer']=dict(mode='rolling_p10_p90',unit='raw_adc12',sample_hz=500,window_samples=1000,
        lower_fraction=.1,upper_fraction=.9,clip=True,ma_samples=1,
        equal_limits_fallback=[.10,.16],source='KuraLab/Volvocine_Pico/Volvocine_Pico;1000-sample rawADC ring,sorted indices100/900,clip+/-0.5')
    seq.update(name=pid,parameter_file=str((CATALOG/f'params_{pid}.yaml').relative_to(ROOT)))
    meta=seq['research_plan'];meta.pop('flex_observer',None)
    meta.update(id=PLAN_ID,preset_id=pid,initial_phase_degrees=current['research_plan']['initial_phase_degrees'],
        reference_initial_phase_rad=current['research_plan']['reference_initial_phase_rad'],
        profile_sha256=fixed.digest(PROFILE),zopt_profile=PROFILE_ID,P=math.pi,Z_squared_integral=power(profile),
        Z_squared_integral_after_payload=power(profile,True),power_rescale_factor=profile['power_rescale_factor'],
        flex_observer=p['flex_observer'],current_reference_plan=str(reference.relative_to(ROOT)),
        current_reference_sha256=fixed.digest(reference),current_reference_session=entry['session'],
        current_input_reference='MA5@50Hz -> session-corrected fixed affine; no clip. Exact closed-loop MA5 distribution is not in saved25Hz raw logs.',
        gain_comparison='Same nominal kappa1, profile L2 power pi, drive and trial conditions. This does not imply equal correction RMS or equal phase-dependent coupling.',
        source_S_limit='Existing single-identification M10 source retained; its fitted-surface normalization is distinct from runtime rolling preprocessing.')
    return seq,p


def prepare(pid,sequence_path,params_path,backup_root):
    seq,p=documents(pid)
    with tempfile.TemporaryDirectory() as td:
        cat=Path(td);name='60mm_zopt'
        for stem,value in [(name,seq),('params_'+name,p)]:
            (cat/f'{stem}.yaml').write_text(yaml.safe_dump(value,allow_unicode=True,sort_keys=False))
        return activate_catalog(name,sequence_path,params_path,backup_root,catalog=cat)


def validate(plan):
    meta=plan.get('research_plan',{})
    if meta.get('id')!=PLAN_ID:return
    seq,p=documents(meta.get('preset_id'))
    if meta!=seq['research_plan']:raise ValueError('曲げ移動正規化の出典・次数・評価条件が不一致です')
    for k in ['sequence_type','feedback_source','current_only','trial_duration_ms','feedback_start_ms','sequence_log_hz',
              'analysis_window_start_s','analysis_window_end_s','kappa','first_start_delay_ms','inter_trial_pause_ms','trial_phase_offsets_rad','phase_labels','paddle']:
        if plan.get(k)!=seq.get(k):raise ValueError('電流実験との共通条件が不一致: '+k)
    if plan['agent_ids']!=[12,13]:raise ValueError('実験ペアが不一致です')
    actual=plan['sync_params_snapshot']
    for k in ['current_only','feedback_source','z_mode','zopt_profile','kappa','kappa_init','center','amplitude','feedback_tau','prc_n','flex_observer']+[f'prc_{v}{n}' for n in range(11) for v in ['a','b']]:
        if actual.get(k,0)!=p.get(k,0):raise ValueError('曲げZまたは移動正規化の条件不一致: '+k)
    if {str(k):v for k,v in actual['omega_by_agent'].items()}!={str(k):v for k,v in p['omega_by_agent'].items()}:raise ValueError('周波数が不一致です')


def validate_target(item,plan):
    p=plan['sync_params_snapshot']
    if item.get('interaction_path')!=PATH:raise ValueError('曲げ1000点P10/P90＋clipのFW経路が未確認です')
    expected={'f_fixed':0,'f_window':1000,'f_clip':1,'f_hz':500,'p_n':10,'p_tau':p['feedback_tau'],'s_center':p['center'],'s_amplitude':p['amplitude'],'p_a0':p['prc_a0']}
    for n in range(1,11):
        for v in ['a','b']:expected[f'p_{v}{n}']=p[f'prc_{v}{n}']
    for key,want in expected.items():
        try:value=float(item[key])
        except (KeyError,TypeError,ValueError):raise ValueError('実機読戻しが未確認: '+key)
        if not math.isfinite(value) or abs(value-want)>2e-5:raise ValueError('実機の曲げ/Z条件が不一致: '+key)
    stamp=item.get('flex_status_timestamp')
    if stamp is None or not 0<=time.time()-float(stamp)<=10:raise ValueError('曲げ処理と10次係数の最新読戻し待ちです')
    if not 0<float(item.get('f_adc',0))<4095:raise ValueError('曲げADC入力の状態が未確認です')


def completed(experiments_dir):
    out=[]
    for path in Path(experiments_dir).glob('sequence_*/sequence_plan.json'):
        try:
            plan=json.loads(path.read_text())['plan'];meta=plan.get('research_plan',{})
            if meta.get('id')!=PLAN_ID:continue
            from flex_convergence_analysis import analyze
            status=json.loads(path.with_name('sequence_status.json').read_text())
            if status.get('status')!='completed':continue
            analyze(path.parent,write=False)
            out.append(dict(preset_id=meta['preset_id'],session_id=status['final_upload']['session_id']))
        except (OSError,ValueError,KeyError,TypeError,IndexError):continue
    return out


def export():
    CATALOG.mkdir(exist_ok=True);create_profile()
    for pid in PRESETS:
        seq,p=documents(pid)
        for name,value in [(pid,seq),('params_'+pid,p)]:
            (CATALOG/f'{name}.yaml').write_text(yaml.safe_dump(value,allow_unicode=True,sort_keys=False))


if __name__=='__main__':export()
