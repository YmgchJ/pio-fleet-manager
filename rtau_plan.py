"""R-tau comparison A/C (2026-11-17): 60 mm, kappa 1, Lab MTG processing.

A: existing bend Zopt, C: bend+current (min tau s.t. R>=R[A], int(Zf^2+ZI^2)<=pi).
Firmware: pico_w_rtau_two_sensor / ota_rtau_two_sensor (rolling 2 s P10/P90 bend,
MA5 + fixed affine current). Per Z: one 60 s kappa0 calibration (current center only),
then tau block (10 trials, +/-60 deg, Delta omega 0, 60 s) and lock blocks base7 + extra6
(Delta omega -0.30..+0.30, 120 s). The same calibration serves all blocks of that Z;
a reboot or a different Z requires a new calibration.
"""
from pathlib import Path
import copy, hashlib, json, math, subprocess, tempfile
import numpy as np
import pandas as pd
import yaml
import current_offset_plan as offset
from current_zopt_plan import ROOT, activate_preset

# Partner robot: ID13 was replaced by ID14 on 2026-11-13 (ID13 bend sensor failed).
# ID14 reuses ID13's design values (Z, current width/center, raw-mA reference surface);
# the pre-run calibration corrects only the current center.
# Reference robot: ID12 bend sensor failed on 2026-11-16; ID8 takes over (ID6 bend bad, ID2 bend swing too small) and reuses ID12's
# design values (modules treated as equivalent, no re-identification; user decision 2026-11-16).
REF, PARTNER = 8, 14
SOURCE_REF, SOURCE_PARTNER = 12, 13
AGENTS = (REF, PARTNER)
DESIGN_SOURCE = {REF: SOURCE_REF, PARTNER: SOURCE_PARTNER}   # robot -> robot whose design values it reuses

CAL_ID = 'rtau60_calibration_v1'
TAU_ID = 'rtau60_tau_v1'
LOCK_ID = 'rtau60_lock_v1'
IDENT_ID = 'rtau60_ident_v1'
PLAN_IDS = (CAL_ID, TAU_ID, LOCK_ID, IDENT_ID)
KINDS = {'A': 'rtau_A', 'C': 'rtau_C'}
BLOCKS = ('calibration', 'tau10', 'lock_base7', 'lock_extra6')
PRESETS = tuple(f'{k}_{b}' for k in KINDS for b in BLOCKS) + ('ident_x3',)
IDENT_TRIALS = 3
# A uses no current (Z_I = 0): its blocks need no pre-run calibration (user decision 2026-11-13).
NO_CAL_KINDS = ('A',)
NOCAL_ID = 'nocal_A'


def needs_calibration(pid):
    return not (pid.endswith('calibration') or pid == 'ident_x3' or pid[0] in NO_CAL_KINDS)


def nocal_record(kind):
    base = _remap_partner(copy.deepcopy(offset.documents('60mm_mean_zopt_base7')[1]))
    agents, commands = {}, {}
    for aid in AGENTS:
        b = base['current_observer']['by_agent'][str(aid)]
        agents[str(aid)] = dict(current=dict(offset_mA=0.0, base_center_mA=b['center_mA'],
                                             corrected_center_mA=b['center_mA'], width_mA=b['width_mA']))
        commands[str(aid)] = {KINDS[kind]: f'DUAL_CONFIG,profile:{KINDS[kind]},cal:{NOCAL_ID},ic:{b["center_mA"]:.9f},id:{b["width_mA"]:.9f}'}
    return dict(schema=1, calibration_id=NOCAL_ID, kind=kind, session_id=None, sequence_dir=None,
                agents=agents, commands_not_sent=commands, note='Z_I = 0: current center not used')
TAU_ANGLES = [60, -60] * 5
INTERACTION_PATH = 'rtau60_rolling_flex_fixed_current_ma5'
CATALOG = ROOT / 'fleet/rtau_compare_60mm'
FW_DIR = ROOT / 'firmware/pico_robot'
DESIGN = ROOT / 'reports/weekly_report_20261117/fig/rtau/z_coefficients.npz'
# Bend sanity (log a2 = flex ADC >> 2). The swing differs between robots (ID14 about 1/8 of
# ID12), so judge by how clearly the bend follows the own stroke: std of the own-phase
# Fourier fit (5 harmonics) / residual std. Normal robots 1.2-1.3; passive joint tightened
# (2026-11-05..13) 0.1-0.5; sensor at ~0 V (ID13, 11-13) is caught by the low-code fraction.
BEND_MIN_SNR = 0.8
BEND_LOW_CODE = 8
BEND_MAX_LOW_FRACTION = 0.05


def bend_check(a2, phase):
    a2 = np.asarray(a2, dtype=float)
    ph = np.asarray(phase, dtype=float)
    X = np.column_stack([np.ones_like(ph)] + [f(k * ph) for k in range(1, 6) for f in (np.cos, np.sin)])
    c, *_ = np.linalg.lstsq(X, a2, rcond=None)
    fit = X @ c
    snr = float(fit.std() / max((a2 - fit).std(), 0.3))
    low = float(np.mean(a2 <= BEND_LOW_CODE))
    swing = float(np.percentile(a2, 90) - np.percentile(a2, 10))
    return dict(swing=swing, snr=snr, low_fraction=low, ok=bool(snr >= BEND_MIN_SNR and low <= BEND_MAX_LOW_FRACTION))


def build_id():
    """Same digest as firmware/pico_robot/scripts/diagnostic_build_id.py."""
    d = hashlib.sha256()
    files = sorted((FW_DIR / 'src').glob('*')) + sorted((FW_DIR / 'include').glob('*.h')) + [FW_DIR / 'platformio.ini', FW_DIR / 'scripts/diagnostic_build_id.py']
    for p in files:
        if p.is_file() and 'wifi' not in p.name.lower() and p.name != 'agent_id_mapper.h':
            d.update(str(p.relative_to(FW_DIR)).encode()); d.update(p.read_bytes())
    return 'pdg1-' + d.hexdigest()[:20]


def _remap_partner(doc):
    """Rename design-source IDs (12, 13) of the current-offset documents to the robots in use."""
    m = {src: dst for dst, src in DESIGN_SOURCE.items() if src != dst}
    if not m:
        return doc
    ms = {str(k): str(v) for k, v in m.items()}
    def walk(x):
        if isinstance(x, dict):
            return {(ms.get(k, k) if isinstance(k, str) else m.get(k, k) if isinstance(k, int) else k): walk(v)
                    for k, v in x.items()}
        if isinstance(x, list):
            return [walk(v) for v in x]
        return x
    doc = walk(doc)
    for key in ('agents', 'agent_ids'):
        if key in doc:
            doc[key] = [m.get(a, a) for a in doc[key]]
    for key in ('phase_reference_agent', 'phase_partner_agent'):
        if doc.get(key) in m:
            doc[key] = m[doc[key]]
    return doc


def documents(pid):
    if pid not in PRESETS:
        raise ValueError('未登録のR-τ比較条件です')
    if pid == 'ident_x3':
        return _ident_documents()
    kind, block = pid.split('_', 1)
    base = {'calibration': '60mm_mean_calibration', 'tau10': '60mm_mean_zopt_base7',
            'lock_base7': '60mm_mean_zopt_base7', 'lock_extra6': '60mm_mean_zopt_extra6'}[block]
    s, p = (copy.deepcopy(x) for x in offset.documents(base))
    s, p = _remap_partner(s), _remap_partner(p)
    rid = CAL_ID if block == 'calibration' else TAU_ID if block == 'tau10' else LOCK_ID
    s.update(name='rtau60_' + pid, current_only=False, feedback_source='dual',
             phase_reference_agent=REF, phase_partner_agent=PARTNER, phase_difference_definition=f'phi{PARTNER}-phi{REF}')
    m = dict(id=rid, preset_id=pid, paddle_mm=60, kind=kind, dual_profile=KINDS[kind], agents=list(AGENTS),
             partner_design_source=f'ID{SOURCE_PARTNER} values reused for ID{PARTNER}',
             reference_design_source=f'ID{SOURCE_REF} values reused for ID{REF}',
             bend_observer='rolling_1000sample_p10_p90_500hz (Lab MTG)', current_observer='MA5_50hz_fixed_affine_pre_run_center',
             design_sha256=hashlib.sha256(DESIGN.read_bytes()).hexdigest(), expected_fw_build=build_id(),
             calibration_scope='one calibration per Z, shared by tau10/base7/extra6; recalibrate after reboot')
    if block == 'tau10':
        ref = float(s['trial_phase_offsets_rad'][str(REF)][3])          # Delta omega 0 starting phase of the reference robot
        s.update(sequence_type='phase_sweep', trial_duration_ms=60000, sequence_log_hz=25,
                 analysis_window_start_s=10., analysis_window_end_s=60.,
                 phase_differences_rad=[math.radians(a) % math.tau for a in TAU_ANGLES],
                 phase_labels=[f'initial_{a:+04d}deg_{j + 1:02d}' for j, a in enumerate(TAU_ANGLES)],
                 trial_phase_offsets_rad={str(REF): [ref] * len(TAU_ANGLES),
                                          str(PARTNER): [(ref + math.radians(a)) % math.tau for a in TAU_ANGLES]})
        for k in ('delta_omega_rad', 'delta_omega_labels'):
            s.pop(k, None)
        m.update(initial_phase_degrees=TAU_ANGLES, display_delta_omega_rad_s=[0.] * len(TAU_ANGLES),
                 tau_rule='ensemble of 10 trials; stroke-averaged psi; exponential fit while 10<=|psi-mu|<=30 deg')
    elif block.startswith('lock'):
        m.update(display_delta_omega_rad_s=[-v for v in s['delta_omega_rad']], lock_criterion_deg=18,
                 lock_window_s=[60, 120])
    s['research_plan'] = m
    p['kappa'] = s['kappa']
    p['current_observer']['phase_cycles'] = 1
    p['dual_controller'] = dict(profile=KINDS[kind], calibration=None)
    s['parameter_file'] = str((CATALOG / f'params_{pid}.yaml').relative_to(ROOT))
    return s, p


def _ident_documents():
    """Open-loop identification of the current pair (kappa 0, 140 s x 3, 50 Hz, omega 3pi / 2.9pi)."""
    s, p = documents('A_calibration')
    n = IDENT_TRIALS
    s.update(name='rtau60_ident_x3', trial_duration_ms=140000, sequence_log_hz=50,
             analysis_window_start_s=10., analysis_window_end_s=130.,
             delta_omega_rad=[s['delta_omega_rad'][0]] * n, delta_omega_labels=[f'open_loop_rep{j + 1}' for j in range(n)],
             trial_phase_offsets_rad={k: [v[0]] * n for k, v in s['trial_phase_offsets_rad'].items()})
    s['research_plan'].update(id=IDENT_ID, preset_id='ident_x3', kind='ident', dual_profile=KINDS['A'],
                              purpose=f'compare coupling (S) of ID{REF}/{PARTNER} with ID{SOURCE_REF}/{SOURCE_PARTNER}')
    s['parameter_file'] = str((CATALOG / 'params_ident_x3.yaml').relative_to(ROOT))
    return s, p


def estimate(path):
    """Current center correction from a completed rtau calibration (same rule as current_offset_plan)."""
    path = Path(path)
    snap = json.loads((path / 'sequence_plan.json').read_text())
    plan = snap['plan']
    m = plan['research_plan']
    if m.get('id') != CAL_ID:
        raise ValueError('R-τ比較用の校正測定ではありません')
    st = json.loads((path / 'sequence_status.json').read_text())
    if st.get('status') != 'completed':
        raise ValueError('校正測定が完了していません')
    for k, v in [('kappa', 0), ('trial_duration_ms', 60000), ('sequence_log_hz', 50)]:
        if plan.get(k) != v:
            raise ValueError('校正条件が不一致: ' + k)
    up = st['final_upload']
    csv = Path(up['merged_csv'])
    df = pd.read_csv(csv)
    raw = np.load(offset.RAW)
    base = _remap_partner(copy.deepcopy(offset.documents('60mm_mean_zopt_base7')[1]))
    series, acks = {}, {}
    for aid in AGENTS:
        ack = [e for e in st['event_log'] if e.get('agent_id') == aid and e.get('event') == 'UPLOAD_DONE'][-1]
        if ack.get('interaction_path') != INTERACTION_PATH or ack.get('kappa') != 0 or ack.get('ina_ready') != 1:
            raise ValueError('R-τ専用FWでのκ0校正ではありません')
        if ack.get('dual_cal') != snap['sequence_id'] or int(ack.get('dual_fault', 1)) != 0:
            raise ValueError('校正IDまたは状態が不一致です')
        if (ack.get('servo_center'), ack.get('servo_amplitude')) != (110., 75.):
            raise ValueError('指令中心・振幅が不一致です')
        a = df[df.agent_id == aid]
        start = int(ack['trial_start_micros24_all'].split(';')[0])
        t = (a.micros32.to_numpy() - start) * 256e-6
        keep = (t >= 0) & (t <= 60.001)
        a, t = a.loc[keep], t[keep]
        if len(a) != up['log_end'][str(aid)]['records'] or t[-1] < 59.9 or np.max(np.diff(t)) > .1:
            raise ValueError('校正ログの件数・連続性を確認してください')
        win = (t >= 10) & (t <= 50)
        bc = bend_check(a.a2.to_numpy(float)[win], a.a0.to_numpy(float)[win] * 2 * np.pi / 255)
        if not bc['ok']:
            raise ValueError(f"ID{aid}の曲げがストロークに追従していません（追従／ノイズ比{bc['snr']:.2f}，正常は1.2前後，0V付近{bc['low_fraction'] * 100:.0f}%）．受動関節と曲げセンサの接続を確認してください")
        acks[aid] = dict(bend=bc)
        ph = np.unwrap(a.a0.to_numpy(float) * 2 * np.pi / 255)
        ma = np.convolve((a.a1.to_numpy(float) - 128) * 1000 / 127, np.ones(5) / 5, mode='full')[:len(t)]
        series[aid] = (t, ph, ma)
    agents, commands = {}, {}
    for aid in AGENTS:
        t, p, ma = series[aid]
        pt, pp, _ = series[PARTNER if aid == REF else REF]
        mask = (t >= 10) & (t <= 50)
        q = np.interp(t[mask], pt, pp)
        src = DESIGN_SOURCE[aid]
        coeff = np.mean([raw[f'raw_mA_60_{src}_{h}'] for h in range(1, 11)], axis=0)
        pred = np.einsum('ni,ij,nj->n', offset.basis(p[mask]), coeff, offset.basis(q))
        b = base['current_observer']['by_agent'][str(aid)]
        delta = float(np.mean(ma[mask] - pred))
        center = b['center_mA'] + delta
        agents[str(aid)] = dict(bend=acks[aid]['bend'], current=dict(offset_mA=delta, base_center_mA=b['center_mA'],
                                             corrected_center_mA=center, width_mA=b['width_mA']))
        commands[str(aid)] = {n: f'DUAL_CONFIG,profile:{n},cal:{snap["sequence_id"]},ic:{center:.9f},id:{b["width_mA"]:.9f}'
                              for n in KINDS.values()}
    return dict(schema=1, calibration_id=snap['sequence_id'], kind=m['kind'], session_id=up['session_id'],
                sequence_dir=str(path.resolve()), agents=agents, commands_not_sent=commands,
                csv_sha256=hashlib.sha256(csv.read_bytes()).hexdigest(),
                raw_reference_sha256=hashlib.sha256(offset.RAW.read_bytes()).hexdigest())


def calibrations(experiments_dir=offset.EXPERIMENTS, *, include_invalid=False):
    rows = []
    for path in Path(experiments_dir).glob('sequence_*/sequence_plan.json'):
        try:
            if json.loads(path.read_text())['plan'].get('research_plan', {}).get('id') != CAL_ID:
                continue
            r = estimate(path.parent)
            rows.append(dict(session_id=r['session_id'], kind=r['kind'], sequence_dir=str(path.parent), valid=True,
                             agents=r['agents']))
        except (ValueError, KeyError, OSError, TypeError, IndexError) as exc:
            if include_invalid:
                rows.append(dict(session_id=path.parent.name, valid=False, error=str(exc)))
    return sorted(rows, key=lambda r: r['session_id'], reverse=True)


def prepare(pid, sequence_path, params_path, backup_root, session_id=None, experiments_dir=offset.EXPERIMENTS):
    s, p = documents(pid)
    record = None
    if not needs_calibration(pid) and pid[0] in NO_CAL_KINDS and not pid.endswith('calibration'):
        record = nocal_record(pid[0])
        p['dual_controller']['calibration'] = record
        s['research_plan']['calibration_session'] = None
    elif needs_calibration(pid):
        found = [r for r in calibrations(experiments_dir) if r['session_id'] == session_id and r['kind'] == pid[0]]
        if len(found) != 1:
            raise ValueError('同じZ用に回収した校正ログを選択してください')
        record = estimate(found[0]['sequence_dir'])
        p['dual_controller']['calibration'] = record
        s['research_plan']['calibration_session'] = session_id
        for aid, row in record['agents'].items():
            p['current_observer']['by_agent'][aid]['center_mA'] = row['current']['corrected_center_mA']
    with tempfile.TemporaryDirectory() as td:
        cat = Path(td)
        alias = '60mm_mean_zopt_base7'
        (cat / f'{alias}.yaml').write_text(yaml.safe_dump(s, allow_unicode=True, sort_keys=False))
        (cat / f'params_{alias}.yaml').write_text(yaml.safe_dump(p, allow_unicode=True, sort_keys=False))
        backup = activate_preset(alias, sequence_path, params_path, backup_root, catalog=cat)
    return backup, record


def validate(plan):
    m = plan.get('research_plan', {})
    pid = m.get('preset_id')
    s, p = documents(pid)
    if m['id'] != s['research_plan']['id']:
        raise ValueError('校正・τ・ロック幅の条件不一致')
    if plan['agent_ids'] != list(AGENTS) or plan['paddle'] != 'mid':
        raise ValueError(f'ID{REF}/{PARTNER}・60mmにそろえてください')
    for k in ['kappa', 'trial_duration_ms', 'sequence_log_hz', 'feedback_start_ms', 'sequence_type']:
        if plan[k] != s[k]:
            raise ValueError('R-τ比較の設定不一致: ' + k)
    if plan.get('trial_phase_offsets_rad') != s['trial_phase_offsets_rad']:
        raise ValueError('開始位相が指定値と異なります')
    if m.get('design_sha256') != s['research_plan']['design_sha256'] or m.get('expected_fw_build') != build_id():
        raise ValueError('Z設計またはFWが変更されています')
    if plan.get('current_only') is not False or plan.get('feedback_source') != 'dual':
        raise ValueError('センサ経路が不一致です')
    actual = plan['sync_params_snapshot']
    if actual.get('dual_controller', {}).get('profile') != s['research_plan']['dual_profile']:
        raise ValueError('制御則が不一致です')
    for aid in [str(a) for a in AGENTS]:
        if actual['current_observer']['by_agent'][aid]['width_mA'] != p['current_observer']['by_agent'][aid]['width_mA']:
            raise ValueError('固定電流幅が不一致です')
    ref = actual['dual_controller'].get('calibration')
    if needs_calibration(pid):
        if not ref or ref.get('kind') != pid[0] or estimate(ref['sequence_dir']) != ref:
            raise ValueError('校正出典・値が変更されています')
    elif pid[0] in NO_CAL_KINDS and not pid.endswith('calibration'):
        if ref != nocal_record(pid[0]):
            raise ValueError('Aの校正なし設定が変更されています')
    if actual.get('feedback_tau') != 0 or actual.get('center') != 110 or actual.get('amplitude') != 75:
        raise ValueError('指令条件または追加フィルタが不一致')


def validate_targets(robots, plan, *, require_applied=True):
    cal = plan['research_plan']['id'] in (CAL_ID, IDENT_ID)
    ref = plan['sync_params_snapshot'].get('dual_controller', {}).get('calibration')
    errors, targets = [], []
    for aid in AGENTS:
        row = next((r for r in robots if int(r.get('id', 0)) == aid), {})
        for key, value in {'paused': 1, 'params': 1, 'mode': 'precalibrated_two_sensor',
                           'interaction_path': INTERACTION_PATH, 'build': build_id()}.items():
            if row.get(key) != value:
                errors.append(f'ID{aid}: {key}が未確認/不一致')
        if not row.get('ip'):
            errors.append(f'ID{aid}: IPなし')
        if not cal:
            if not ref:
                raise ValueError('校正ログを選択してください')
            if row.get('dual_cal') != ref['calibration_id'] or row.get('dual_cal_ready') != 1:
                errors.append(f'ID{aid}: 校正IDの読戻し不一致（再起動した場合は再校正）')
            if require_applied:
                rr = ref['agents'][str(aid)]['current']
                for key, value in [('dual_cur_c', rr['corrected_center_mA']), ('dual_cur_d', rr['width_mA']), ('kappa', 1.)]:
                    if row.get(key) is None or abs(float(row[key]) - value) > 1e-3:
                        errors.append(f'ID{aid}: {key}読戻し不一致')
                if row.get('dual_configured') != 1 or row.get('dual_fault') != 0 or row.get('dual_profile') != KINDS[plan['research_plan']['kind']]:
                    errors.append(f'ID{aid}: 制御則の適用が未確認')
        targets.append(dict(id=aid, ip=row.get('ip')))
    if errors:
        raise ValueError('; '.join(errors))
    return targets


def export():
    CATALOG.mkdir(exist_ok=True)
    for pid in PRESETS:
        s, p = documents(pid)
        (CATALOG / f'{pid}.yaml').write_text(yaml.safe_dump(s, allow_unicode=True, sort_keys=False))
        (CATALOG / f'params_{pid}.yaml').write_text(yaml.safe_dump(p, allow_unicode=True, sort_keys=False))


if __name__ == '__main__':
    export()
