"""Fixed-scale, single-identification flex initial-phase experiment (offline)."""
from __future__ import annotations
import copy
import hashlib
import json
import math
import random
import time
from pathlib import Path
import yaml
from flex_hw_kappa1_plan import activate_preset as activate_catalog
from current_convergence_plan import documents as current_documents

ROOT=Path(__file__).resolve().parents[1]
PLAN_ID='flex_convergence_60mm_fixed_v1'
PRESETS=tuple(f'60mm_flex_initial_set{i}' for i in range(1,6))
CATALOG=ROOT/'fleet/flex_convergence_60mm'
SOURCE=ROOT/'reports/impulsive_interaction/20261022_flex_hw_lock/design_manifest.json'
PROFILE=ROOT/'fleet/zopt_profiles/flex_hw_60mm_zopt.yaml'
PARAM_SOURCE=ROOT/'fleet/flex_hw_kappa1_7point/params_60mm_zopt.yaml'
PATH='flex_500hz_log_a2_fixed_affine'


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def documents(pid):
    if pid not in PRESETS:raise ValueError('未登録の曲げ初期位相差条件です')
    block=PRESETS.index(pid)+1
    # Identical absolute start phases and trial orders to the current five sets.
    sequence,_=current_documents(f'60mm_mean_initial_set{block}')
    sequence=copy.deepcopy(sequence)
    params=yaml.safe_load(PARAM_SOURCE.read_text())
    source=next(r for r in json.loads(SOURCE.read_text())['designs'] if r['paddle_mm']==60 and r['z_mode']=='zopt')
    profile=yaml.safe_load(PROFILE.read_text())
    if source['session'].replace('_','')!=str(profile['source_session']).replace('_','') or profile['sfunc_M']!=10 or profile['sfunc_N']!=10 or profile['prc_n']!=10:
        raise ValueError('単一試行S・10次Zの出典が不一致です')
    observer=dict(mode='fixed_affine',unit='log_a2_byte',clip=False,sample_hz=500,ma_samples=1,
        input='encodeFlexForLog(rawADC): clamp(rawADC<<2,0,4095)>>4; same byte as recorded a2',
        source_session=source['session'],source_rep=source['rep'],
        source_manifest_sha256=digest(SOURCE),profile_sha256=digest(PROFILE),
        by_agent={str(r['agent']):dict(center=r['surface_center_a2'],width=r['surface_width_a2']) for r in source['per_agent']},
        normalization='(logged-byte-domain flex - single-trial fitted-S midpoint) / fitted-S range; no rolling/no affine-output clipping')
    params['flex_observer']=observer
    sequence.update(name=f'flex_convergence_{pid}',current_only=False,feedback_source='flex',
        flex_sensor_present=True,parameter_file=str((CATALOG/f'params_{pid}.yaml').relative_to(ROOT)))
    old=sequence['research_plan']
    sequence['research_plan']={k:old[k] for k in ['block','initial_phase_degrees','reference_initial_phase_rad','randomization_seed','expected_records_per_agent','phase_difference_definition']}
    sequence['research_plan'].update(id=PLAN_ID,preset_id=pid,paddle_mm=60,mount_angle_deg=0,
        freedom='central_vertical_rotation_1DOF',s_trials=1,sfunc_order=10,z_fourier_order=10,
        z_name='Z_opt,1',zopt_profile='flex_hw_60mm_zopt',P=math.pi,
        source_session=source['session'],source_rep=source['rep'],profile_sha256=digest(PROFILE),
        source_manifest_sha256=digest(SOURCE),flex_observer=observer,
        display_delta_omega_rad_s=[0.]*6,phase_convention='phi2-phi1',
        convergence_reference='zero_phase',convergence_tolerance_deg=36,convergence_origin_s=10,
        convergence_window_s=[10,120],steady_window_s=[60,120],
        convergence_rule='first time after FB onset within0 +/-36deg, remaining through trial end; nonconvergence retained',
        secondary_convergence_reference='per-trial circular mean over60-120s',
        secondary_tolerance_deg=36,first_entry_separately=True,
        comparison_current_plan='current_convergence_60mm_v1')
    return sequence,params


def prepare(pid,sequence_path,params_path,backup_root):
    # Use the existing atomic catalog writer, without any hardware I/O.
    import tempfile
    sequence,params=documents(pid)
    with tempfile.TemporaryDirectory() as tmp:
        catalog=Path(tmp);internal='60mm_zopt'
        for name,value in [(internal,sequence),('params_'+internal,params)]:
            (catalog/f'{name}.yaml').write_text(yaml.safe_dump(value,allow_unicode=True,sort_keys=False))
        return activate_catalog(internal,sequence_path,params_path,backup_root,catalog=catalog)


def validate(plan):
    m=plan.get('research_plan',{})
    if m.get('id')!=PLAN_ID:return
    sequence,params=documents(m.get('preset_id'))
    if m!=sequence['research_plan']:raise ValueError('曲げ実験の出典・次数・評価条件・正規化が不一致です')
    fields=['sequence_type','feedback_source','current_only','trial_duration_ms','feedback_start_ms',
            'sequence_log_hz','analysis_window_start_s','analysis_window_end_s','kappa',
            'first_start_delay_ms','inter_trial_pause_ms','trial_phase_offsets_rad','phase_labels','paddle']
    for field in fields:
        if plan.get(field)!=sequence.get(field):raise ValueError('曲げ初期位相差の条件不一致: '+field)
    if plan['agent_ids']!=[12,13]:raise ValueError('今回の固定ペアと不一致です')
    actual=plan['sync_params_snapshot']
    fields=['current_only','feedback_source','z_mode','zopt_profile','kappa','kappa_init',
            'center','amplitude','feedback_tau','prc_n','omega_by_agent','flex_observer']
    fields += [f'prc_{v}{n}' for n in range(11) for v in ['a','b']]
    for field in fields:
        if field=='omega_by_agent':
            if {str(k):v for k,v in actual[field].items()}!={str(k):v for k,v in params[field].items()}:raise ValueError('曲げ周波数が不一致です')
            continue
        if actual.get(field,0)!=params.get(field,0):raise ValueError('曲げZ/固定正規化の条件不一致: '+field)


def validate_target(item,plan):
    p=plan['sync_params_snapshot'];obs=p['flex_observer'];row=obs['by_agent'][str(item['id'])]
    if item.get('interaction_path')!=PATH:raise ValueError('固定曲げ正規化FWが未確認です。旧移動正規化では開始できません')
    if item.get('f_fixed')!=1:raise ValueError('曲げ固定正規化の有効化を確認できません')
    stamp=item.get('flex_status_timestamp')
    if stamp is None or not 0<=time.time()-float(stamp)<=10:raise ValueError('曲げ固定尺度・高次係数の最新読戻し待ちです')
    expected={'f_center':row['center'],'f_width':row['width'],'p_n':10,'p_tau':0,'s_center':110,'s_amplitude':75,'p_a0':p['prc_a0']}
    for n in range(1,11):
        for v in ['a','b']:expected[f'p_{v}{n}']=p[f'prc_{v}{n}']
    for key,want in expected.items():
        try:value=float(item[key])
        except (KeyError,ValueError,TypeError):raise ValueError('実機の設定読戻しが未確認: '+key)
        if not math.isfinite(value) or abs(value-want)>2e-5:raise ValueError('実機の曲げ/Z設定が不一致: '+key)
    try:code=float(item['f_code'])
    except (KeyError,ValueError,TypeError):raise ValueError('曲げ入力の符号化状態が未確認です')
    if not 0<code<255:raise ValueError('曲げログ入力が符号化範囲端です。センサ状態を確認してください')


def completed(experiments_dir):
    out=[]
    for path in Path(experiments_dir).glob('sequence_*/sequence_plan.json'):
        try:
            p=json.loads(path.read_text())['plan'];m=p.get('research_plan',{})
            if m.get('id')!=PLAN_ID:continue
            validate(p);st=json.loads(path.with_name('sequence_status.json').read_text());up=st['final_upload']
            if st['status']!='completed' or not Path(up['merged_csv']).is_file():continue
            if any(up['log_end'][str(a)].get('records',0)<=0 or not up['log_end'][str(a)].get('ok') for a in [12,13]):continue
            if any([r for r in st['event_log'] if r.get('agent_id')==a and r.get('event')=='UPLOAD_DONE'][-1].get('interaction_path')!=PATH for a in [12,13]):continue
            from flex_convergence_analysis import analyze
            analyze(path.parent,write=False)
            out.append(dict(preset_id=m['preset_id'],session_id=up['session_id']))
        except (OSError,ValueError,KeyError,TypeError,IndexError):continue
    return out


def export():
    CATALOG.mkdir(exist_ok=True)
    for pid in PRESETS:
        sequence,params=documents(pid)
        for name,value in [(pid,sequence),('params_'+pid,params)]:
            (CATALOG/f'{name}.yaml').write_text(yaml.safe_dump(value,allow_unicode=True,sort_keys=False))


if __name__=='__main__':export()
