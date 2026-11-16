import asyncio,copy,csv,json,math,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
import yaml
import flex_kappa_convergence_plan as gain
import flex_rolling_convergence_plan as rolling
from test_flex_rolling_convergence_plan import RollingFlexTests
from experiment_sequence import SequenceValidationError
from flex_convergence_analysis import analyze
from sync_params import build_param_payload
import server


class FlexGainTests(unittest.TestCase):
    setUp=RollingFlexTests.setUp
    targets=RollingFlexTests.targets

    def plan(self):
        gain.prepare(gain.PRESET,self.seq,self.params,self.root/'backups')
        return self.controller._load_plan(None)

    def test_five_gains_same_observer_and_phase_with_strict_fw_readback(self):
        plan=self.plan();s,p=rolling.documents(rolling.PRESETS[0])
        self.assertEqual(plan['trial_kappas'],[1,2,5,10,20]);self.assertEqual(plan['research_plan']['initial_phase_degrees'],[150]*5)
        self.assertEqual(plan['sync_params_snapshot']['flex_observer'],p['flex_observer'])
        self.assertEqual(plan['research_plan']['expected_records_per_agent'],15000)
        for aid in [12,13]:
            for off in plan['trial_phase_offsets_rad'][str(aid)]:
                self.assertEqual(off,s['trial_phase_offsets_rad'][str(aid)][2])
            command=self.controller.build_arm_command('test',1,plan['phase_labels'][0],plan['phase_differences_rad'][0],5,aid,plan)
            self.assertIn('kappas:1;2;5;10;20',command);self.assertLess(len(command),1024)
            self.assertLess(len(build_param_payload(aid,plan['sync_params_snapshot'])),1024)
        rows=self.targets(plan);self.controller.target_provider=lambda ids:rows
        with self.assertRaisesRegex(SequenceValidationError,'試行別κ'):self.controller._validate_targets([12,13],plan)
        for row in rows:row['seq_kappas']=1
        self.assertEqual(self.controller._validate_targets([12,13],plan)[0]['f_window'],1000)
        for key,value in [('f_fixed',1),('f_clip',0),('p_a10',.25),('f_window',100),('kappa',2),('seq_kappas',0)]:
            bad=copy.deepcopy(rows);bad[0][key]=value;self.controller.target_provider=lambda ids,b=bad:b
            with self.subTest(key=key),self.assertRaises(SequenceValidationError):self.controller._validate_targets([12,13],plan)
        raw=yaml.safe_load(self.seq.read_text());raw['trial_kappas']=[1,2,5,10,10];self.seq.write_text(yaml.safe_dump(raw))
        with self.assertRaises(SequenceValidationError):self.controller._load_plan(None)

    def test_api_busy_guard_flex_ota_selection_and_global_start_guard(self):
        self.plan();self.assertIn('/api/experiment/flex-kappa-plan',{r.path for r in server.app.routes})
        ctrl=Mock();ctrl.ACTIVE_STATES={'running'};ctrl.get_status.return_value={'status':'awaiting_upload'}
        with patch.object(server,'sequence_controller',ctrl),patch.object(gain,'prepare') as prepare:
            with self.assertRaises(server.HTTPException):asyncio.run(server.select_flex_kappa_preset(server.FlexConvergenceRequest(preset_id=gain.PRESET)))
            prepare.assert_not_called()
        with patch.object(server,'_sequence_config_path',return_value=self.seq):
            self.assertEqual(server._pio_ota_env_name(),'ota_flex_fb')
            self.assertEqual(server._pio_usb_env_name(),'pico_w_flex_fb')
            with self.assertRaises(server.HTTPException):asyncio.run(server.send_global_command(server.GlobalCommandRequest(command='START')))

    def test_analysis_uses_all_five_trials_and_actual_kappa_events(self):
        plan=self.plan();d=self.root/'sequence';d.mkdir();path=d/'data.csv';events=[]
        with path.open('w') as f:
            w=csv.DictWriter(f,fieldnames=['agent_id','time_local_sec','micros32','a0']);w.writeheader()
            for aid in [12,13]:
                starts=[];fbs=[]
                for i,k in enumerate(gain.GAINS):
                    start=round(i*140/256e-6);starts.append(start);fbs.append(start+round(10/256e-6))
                    events.append(dict(agent_id=aid,trial=i+1,event='STOP',kappa=k,kappa_now=k))
                    for j in range(3000):
                        t=j*.04;phase=3*math.pi*t+(0 if aid==12 else math.radians(150)*math.exp(-max(t-10,0)*.2))
                        w.writerow(dict(agent_id=aid,time_local_sec=i*140+t,micros32=start+round(t/256e-6),a0=round((phase%math.tau)/math.tau*255)))
                events.append(dict(agent_id=aid,event='UPLOAD_DONE',records=15000,interaction_path=rolling.PATH,
                    trial_start_micros24_all=';'.join(map(str,starts)),trial_feedback_micros24_all=';'.join(map(str,fbs))))
        (d/'sequence_plan.json').write_text(json.dumps(dict(plan=plan)))
        status=dict(status='completed',event_log=events,final_upload=dict(merged_csv=str(path),log_end={str(a):dict(ok=True,records=15000) for a in [12,13]}))
        (d/'sequence_status.json').write_text(json.dumps(status));result=analyze(d,write=False)
        self.assertEqual([r['kappa'] for r in result['trials']],list(gain.GAINS));self.assertEqual(len(result['data_quality']),10)
        self.assertTrue(result['initial_phase_in_this_basis_within5deg_all'])
        status['event_log'][0]['kappa_now']=999;(d/'sequence_status.json').write_text(json.dumps(status))
        with self.assertRaisesRegex(ValueError,'実行イベント'):analyze(d,write=False)
        status['event_log'][0].update(event='START',kappa_now=0)
        (d/'sequence_status.json').write_text(json.dumps(status))
        result=analyze(d,write=False)
        self.assertEqual(result['trials'][0]['gain_execution_evidence'][0]['confirmation'],'start_gain_and_persisted_feedback_time')
        status['event_log'].pop(0);(d/'sequence_status.json').write_text(json.dumps(status))
        with self.assertRaisesRegex(ValueError,'実行イベント'):analyze(d,write=False)

if __name__=='__main__':unittest.main()
