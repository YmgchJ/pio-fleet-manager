"""Offline assessment of fixed/rolling flex phase and gain convergence sequences."""
from __future__ import annotations
import argparse
import csv
import json
from pathlib import Path
import numpy as np
from flex_convergence_plan import PLAN_ID, validate, PATH


def settling(t,error,feedback,tolerance=36):
    after=np.flatnonzero(t>=feedback)
    if not len(after):return None,None
    bad=after[error[after]>tolerance];inside=after[error[after]<=tolerance]
    first=float(t[inside[0]]-feedback) if len(inside) else None
    maintained=None if len(bad) and bad[-1]==len(t)-1 else float(t[bad[-1]+1]-feedback if len(bad) else t[after[0]]-feedback)
    return maintained,first


def assess(t,phase,feedback):
    t=np.asarray(t);phase=np.asarray(phase);tail=(t>=60)&(t<=120)
    if not tail.any():raise ValueError('定常評価60–120秒のデータがありません')
    order=np.mean(np.exp(1j*phase[tail]));mean=float(np.angle(order))
    zero=np.rad2deg(abs(np.angle(np.exp(1j*phase))))
    own=np.rad2deg(abs(np.angle(np.exp(1j*(phase-mean)))))
    maintained,first=settling(t,zero,feedback);secondary,_=settling(t,own,feedback)
    return dict(zero36_settle_s=maintained,zero36_first_entry_s=first,final_mean36_settle_s=secondary,
        final_mean_deg=float(np.rad2deg(mean)),final_std_deg=float(np.rad2deg(np.sqrt(-2*np.log(np.clip(abs(order),1e-15,1))))),
        zero36_within10s=maintained is not None and maintained<=10,
        zero36_within2cycles=maintained is not None and maintained<=4/3,
        feedback_start_s=float(feedback))


def analyze(directory,write=True):
    directory=Path(directory);plan=json.loads((directory/'sequence_plan.json').read_text())['plan'];plan_id=plan['research_plan']['id'];expected_path=PATH
    if plan_id==PLAN_ID:validate(plan)
    else:
        import flex_rolling_convergence_plan as rolling
        import flex_kappa_convergence_plan as gain
        if plan_id==gain.PLAN_ID:gain.validate(plan)
        elif plan_id==rolling.PLAN_ID:rolling.validate(plan)
        else:raise ValueError('曲げ収束実験のログではありません')
        expected_path=rolling.PATH
    status=json.loads((directory/'sequence_status.json').read_text());upload=status['final_upload']
    if status['status']!='completed':raise ValueError('両機のログ回収完了後に解析してください')
    series={};columns={12:[],13:[]};quality=[]
    with Path(upload['merged_csv']).open() as f:
        for row in csv.DictReader(f):
            aid=int(row['agent_id'])
            if aid in columns:columns[aid].append([float(row['time_local_sec']),float(row['micros32']),float(row['a0'])])
    for aid in [12,13]:
        ack=[e for e in status['event_log'] if e.get('event')=='UPLOAD_DONE' and e.get('agent_id')==aid][-1]
        if ack.get('interaction_path')!=expected_path:raise ValueError('実行時の曲げ正規化経路が不一致です')
        a=np.array(columns[aid]);ends=upload['log_end'][str(aid)]
        # Nominal25Hz is a capacity estimate. Validate actual recovered counts
        # against both firmware ACK and upload ending, then check time coverage.
        if not len(a) or ack['records']!=len(a) or not ends['ok'] or ends['records']!=len(a):raise ValueError('FW記録数・回収数・CSV件数が不一致です')
        starts=np.array([int(x) for x in ack['trial_start_micros24_all'].split(';')]);fbs=np.array([int(x) for x in ack['trial_feedback_micros24_all'].split(';')])
        cuts=np.r_[0,np.flatnonzero(np.diff(a[:,0])>8)+1,len(a)]
        trials=len(plan['phase_labels'])
        if len(starts)!=trials or len(fbs)!=trials or len(cuts)!=trials+1:raise ValueError('試行区切り・FW時刻マーカーが不一致です')
        for i,(lo,hi) in enumerate(zip(cuts[:-1],cuts[1:])):
            data=a[lo:hi];t=(data[:,1]-starts[i])*256e-6;phase=np.unwrap(data[:,2]*2*np.pi/255)
            if not np.all(np.diff(t)>0) or t[0]<0 or t[0]>.1 or t[-1]<119.8 or np.max(np.diff(t))>.1:raise ValueError('時刻欠損を含む試行は収束判定できません')
            series[aid,i]=(t,phase,float((fbs[i]-starts[i])*256e-6))
            quality.append(dict(module=1 if aid==12 else 2,trial=i+1,records=len(data),first_s=float(t[0]),last_s=float(t[-1]),
                effective_log_hz=float((len(t)-1)/(t[-1]-t[0])),max_gap_s=float(np.max(np.diff(t)))))
    rows=[]
    for i,angle in enumerate(plan['research_plan']['initial_phase_degrees']):
        a,b=series[12,i],series[13,i];lo=max(a[0][0],b[0][0]);hi=min(a[0][-1],b[0][-1],120)
        t=np.unique(np.r_[a[0][(a[0]>=lo)&(a[0]<=hi)],b[0][(b[0]>=lo)&(b[0]<=hi)]])
        phase=np.interp(t,*b[:2])-np.interp(t,*a[:2]);fb=max(a[2],b[2])
        measured=assess(t,phase,fb)
        pre=(t>=1)&(t<=min(9,fb))
        pre_mean=np.angle(np.mean(np.exp(1j*phase[pre])))
        measured['pre_feedback_mean_deg']=float(np.rad2deg(pre_mean))
        measured['pre_feedback_error_from_planned_deg']=float(np.rad2deg(np.angle(np.exp(1j*(pre_mean-np.deg2rad(angle))))))
        measured['final_zero36_hold_s']=0 if measured['zero36_settle_s'] is None else float(t[-1]-fb-measured['zero36_settle_s'])
        if plan.get('trial_kappas'):
            measured['kappa']=plan['trial_kappas'][i]
            measured['gain_execution_evidence']=[]
            for aid in [12,13]:
                events=[e for e in status['event_log'] if e.get('agent_id')==aid and e.get('trial')==i+1 and e.get('event') in ('STOP','FEEDBACK_ON')]
                if any(e.get('kappa')!=measured['kappa'] or e.get('kappa_now')!=measured['kappa'] for e in events):raise ValueError('試行別κの実行イベントが不一致です')
                if events:confirmation='feedback_or_stop_event'
                else:
                    # Underwater UDP events may be lost. Preserve the weaker
                    # evidence level: configured gain at START and the exact
                    # feedback timestamp recovered from persistent FW markers.
                    starts=[e for e in status['event_log'] if e.get('agent_id')==aid and e.get('trial')==i+1 and e.get('event')=='START' and e.get('kappa')==measured['kappa']]
                    if not starts or abs(series[aid,i][2]-plan['feedback_start_ms']/1000)>.02:raise ValueError('試行別κの実行イベントが未確認です')
                    confirmation='start_gain_and_persisted_feedback_time'
                measured['gain_execution_evidence'].append(dict(module=1 if aid==12 else 2,confirmation=confirmation))
        rows.append(dict(trial=i+1,initial_deg=angle,**measured))
    result=dict(plan_id=plan_id,preset_id=plan['research_plan']['preset_id'],
        phase_time_basis='Each module aligned to its own recovered trial-start marker; physical inter-module start offset is not independently measured.',
        initial_phase_in_this_basis_within5deg_all=all(abs(r['pre_feedback_error_from_planned_deg'])<=5 for r in rows),
        criterion='zero phase +/-36deg; maintain to end; final-mean criterion secondary. Times from actual FW feedback markers.',
        nominal_records_per_module=plan['research_plan']['expected_records_per_agent'],record_validation='Actual CSV=FW ACK=upload count; all planned120s trials complete;maximum gap<=0.1s. Nominal rate is not substituted for recorded timestamps.',
        data_quality=quality,trials=rows)
    if write:(directory/'flex_convergence_metrics.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('sequence_dir');args=p.parse_args()
    print(json.dumps(analyze(args.sequence_dir),ensure_ascii=False,indent=2))
