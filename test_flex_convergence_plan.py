import asyncio
import copy
import csv
import json
import math
import tempfile
import subprocess
import time
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
import numpy as np
import yaml
import flex_convergence_plan as m
from experiment_sequence import ExperimentSequenceController,SequenceValidationError
from sync_params import build_param_payload,parse_param_payload
from flex_convergence_analysis import assess,analyze
from session_metadata import _build_experiment_conditions
import server


class FlexConvergenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.seq=self.root/'seq.yaml';self.params=self.root/'params.yaml'
        self.ctrl=ExperimentSequenceController(self.seq,self.root/'experiments',Mock(),lambda ids:[])

    def plan(self,pid=None):
        m.prepare(pid or m.PRESETS[0],self.seq,self.params,self.root/'backups');return self.ctrl._load_plan(None)

    def targets(self,plan):
        p=plan['sync_params_snapshot'];rows=[]
        for aid in [12,13]:
            f=p['flex_observer']['by_agent'][str(aid)]
            row=dict(id=aid,ip='127.0.0.1',paused=1,params=1,src=0,zmode=1,mode='selectable',flex_used=1,
                kappa=1.,omega=3*math.pi,interaction_path=m.PATH,f_fixed=1,f_center=f['center'],f_width=f['width'],f_code=173,
                flex_status_timestamp=time.time(),p_n=10,p_tau=0,s_center=110,s_amplitude=75,p_a0=p['prc_a0'])
            for n in range(1,11):
                for v in ['a','b']:row[f'p_{v}{n}']=p[f'prc_{v}{n}']
            rows.append(row)
        return rows

    def test_five_sets_and_phase_sign_payload_and_capacity(self):
        for pid in m.PRESETS:
            plan=self.plan(pid);research=plan['research_plan'];self.assertEqual(sorted(research['initial_phase_degrees']),[-150,-90,-30,30,90,150])
            self.assertEqual((plan['kappa'],plan['trial_duration_ms'],plan['feedback_start_ms'],plan['sequence_log_hz']),(1,120000,10000,25))
            self.assertEqual(research['convergence_reference'],'zero_phase');self.assertEqual(research['convergence_window_s'],[10,120])
            self.assertEqual(6*120*25,18000)
            for a,b,angle in zip(plan['trial_phase_offsets_rad']['12'],plan['trial_phase_offsets_rad']['13'],research['initial_phase_degrees']):
                self.assertAlmostEqual(math.atan2(math.sin(b-a),math.cos(b-a)),math.radians(angle))
            for aid in [12,13]:
                payload=build_param_payload(aid,plan['sync_params_snapshot']);parsed=parse_param_payload(payload)
                self.assertLess(len(payload),1024);self.assertEqual(parsed['flex_fixed'],1)
                self.assertAlmostEqual(parsed['flex_width'],plan['sync_params_snapshot']['flex_observer']['by_agent'][str(aid)]['width'],places=5)
                command=self.ctrl.build_arm_command('test',1,plan['phase_labels'][0],plan['phase_differences_rad'][0],6,aid,plan)
                self.assertNotIn('phase_diff:-',command)
            self.ctrl.target_provider=lambda ids,p=plan:self.targets(p)
            self.assertEqual(len(self.ctrl._validate_targets([12,13],plan)),2)

    def test_start_rejects_old_fw_wrong_scale_high_order_and_stale_readback(self):
        plan=self.plan();rows=self.targets(plan)
        mutations=[('interaction_path','current_50hz_ma5_rolling_p10_p90'),('f_width',99),('p_a10',9),('flex_status_timestamp',0),('f_code',255),('src',1)]
        for key,value in mutations:
            with self.subTest(key=key):
                bad=copy.deepcopy(rows);bad[0][key]=value;self.ctrl.target_provider=lambda ids,b=bad:b
                with self.assertRaises(SequenceValidationError):self.ctrl._validate_targets([12,13],plan)

    def test_changed_conditions_are_rejected(self):
        self.plan();original=yaml.safe_load(self.seq.read_text())
        for key,value in [('feedback_start_ms',5000),('trial_duration_ms',60000),('sequence_log_hz',50)]:
            bad=copy.deepcopy(original);bad[key]=value;self.seq.write_text(yaml.safe_dump(bad))
            with self.subTest(key=key),self.assertRaises(SequenceValidationError):self.ctrl._load_plan(None)
        self.seq.write_text(yaml.safe_dump(original));p=yaml.safe_load(self.params.read_text());p.pop('flex_observer');self.params.write_text(yaml.safe_dump(p))
        with self.assertRaises(SequenceValidationError):self.ctrl._load_plan(None)

    def test_zero_reference_is_distinct_from_final_mean_and_late_exit(self):
        t=np.arange(0,120.001,.04)
        out=assess(t,np.full_like(t,np.pi/2),10)
        self.assertIsNone(out['zero36_settle_s']);self.assertAlmostEqual(out['final_mean36_settle_s'],0)
        phase=np.where(t<12,np.pi,0.);phase[(t>=80)&(t<81)]=np.pi/2
        out=assess(t,phase,10);self.assertAlmostEqual(out['zero36_first_entry_s'],2);self.assertAlmostEqual(out['zero36_settle_s'],71)

    def test_api_selection_busy_guard_and_flex_build_profile(self):
        plan=self.plan()
        with patch.object(server,'_sequence_config_path',return_value=self.seq):
            self.assertTrue(server._flex_hw_sequence_active());self.assertEqual(server._pio_ota_env_name(),'ota_flex_fb')
        ctrl=Mock();ctrl.ACTIVE_STATES={'running'};ctrl.get_status.return_value={'status':'awaiting_upload'}
        with patch.object(server,'sequence_controller',ctrl),patch.object(m,'prepare') as prepare:
            with self.assertRaises(server.HTTPException):asyncio.run(server.select_flex_convergence_preset(server.FlexConvergenceRequest(preset_id=m.PRESETS[0])))
            prepare.assert_not_called()
        telemetry=server.parse_status_message('FLEX_STATUS,id:12,f_fixed:1,f_center:173,f_width:22,f_code:174,p_a10:0.002193,p_b10:0.002811',12,'127.0.0.1')
        self.assertEqual(telemetry['p_a10'],.002193);self.assertEqual(telemetry['f_code'],174)
        self.assertFalse(server.is_binary_log_packet(b'FLEX_STATUS,id:12,f_fixed:1'))
        with patch.object(server,'_sequence_config_path',return_value=self.seq):
            with self.assertRaises(server.HTTPException) as caught:
                asyncio.run(server.send_global_command(server.GlobalCommandRequest(command='START')))
            self.assertEqual(caught.exception.status_code,409)

    def test_completed_sequence_analysis_uses_firmware_markers(self):
        plan=self.plan();directory=self.root/'completed';directory.mkdir()
        (directory/'sequence_plan.json').write_text(json.dumps({'plan':plan}))
        path=directory/'merged.csv'
        starts=[round(i*140/256e-6) for i in range(6)];fbs=[round((i*140+10)/256e-6) for i in range(6)]
        with path.open('w') as f:
            writer=csv.DictWriter(f,fieldnames=['agent_id','time_local_sec','micros32','a0']);writer.writeheader()
            for aid in [12,13]:
                for i,angle in enumerate(plan['research_plan']['initial_phase_degrees']):
                    for k in range(2977):
                        t=k*120/2977;phase=3*math.pi*t+(.3 if aid==12 else .3+math.radians(angle)*math.exp(-max(0,t-10)/3))
                        writer.writerow(dict(agent_id=aid,time_local_sec=i*140+t,micros32=round((i*140+t)/256e-6),a0=round((phase%(2*math.pi))*255/(2*math.pi))))
        ack=[dict(agent_id=aid,event='UPLOAD_DONE',interaction_path=m.PATH,records=17862,
            trial_start_micros24_all=';'.join(map(str,starts)),trial_feedback_micros24_all=';'.join(map(str,fbs))) for aid in [12,13]]
        status=dict(status='completed',event_log=ack,final_upload=dict(merged_csv=str(path),log_end={str(aid):dict(ok=True,records=17862) for aid in [12,13]}))
        (directory/'sequence_status.json').write_text(json.dumps(status));out=analyze(directory)
        self.assertEqual(len(out['trials']),6)
        for row in out['trials']:
            self.assertAlmostEqual(row['zero36_settle_s'],max(0,3*math.log(abs(row['initial_deg'])/36)),delta=.5)
        metadata=_build_experiment_conditions({'research_plan':plan['research_plan']},plan['sync_params_snapshot'],{})
        self.assertTrue(metadata['feedback']['flex_sensor']['used_in_feedback']);self.assertEqual(metadata['evaluation']['convergence_reference'],'zero_phase')
        # Equal ACK/CSV counts alone must not hide an internal time gap.
        with path.open() as f:recorded=list(csv.DictReader(f))
        kept=[r for r in recorded if not(int(r['agent_id'])==12 and 50<=float(r['time_local_sec'])<=50.3)]
        with path.open('w') as f:
            writer=csv.DictWriter(f,fieldnames=recorded[0].keys());writer.writeheader();writer.writerows(kept)
        n=sum(r['agent_id']=='12' for r in kept);status['event_log'][0]['records']=n;status['final_upload']['log_end']['12']['records']=n
        (directory/'sequence_status.json').write_text(json.dumps(status))
        with self.assertRaisesRegex(ValueError,'時刻欠損'):analyze(directory)

    def test_supplemental_flex_status_preserves_base_state(self):
        msg='STATUS,id:12,paused:1,params:1,src:0,zmode:1,flex_used:1,mode:selectable,interaction_path:'+m.PATH+',build:test,kappa:1,omega:9.425,volt:4'
        protocol=server.UdpDiscoveryProtocol()
        with patch.object(server,'agent_live_state',{}),patch.object(server,'update_agent_ip'),patch.object(server,'log_receiver',Mock()),patch.object(server,'broadcast_telemetry'):
            protocol.datagram_received(msg.encode(),('127.0.0.1',5012))
            protocol.datagram_received(b'FLEX_STATUS,id:12,f_fixed:1,f_center:173,f_width:22,f_code:174,p_a10:0.002193,p_b10:0.002811',('127.0.0.1',5012))
            protocol.datagram_received(msg.encode(),('127.0.0.1',5012))
            self.assertEqual(server.agent_live_state[12]['paused'],1);self.assertEqual(server.agent_live_state[12]['p_a10'],.002193)

    def test_native_observer_matches_log_encoding_without_affine_clipping(self):
        code=self.root/'observer.cpp';binary=self.root/'observer'
        code.write_text('''#include <cassert>
#include <limits>
#include "fixed_flex_observer.h"
int main(){
 for(int raw=0;raw<4096;raw++){
  int encoded=raw<<2;if(encoded>4095)encoded=4095;
  assert(fixed_flex::logCode(raw)==(encoded>>4));
 }
 assert(fixed_flex::value(692,173,22)==0);
 assert(fixed_flex::value(736,173,22)==0.5f);
 assert(fixed_flex::value(780,173,22)==1.f);
 assert(!fixed_flex::valid(173,0));
 assert(!fixed_flex::valid(173,std::numeric_limits<float>::quiet_NaN()));
 assert(fixed_flex::value(780,173,0)==0);
}''')
        subprocess.run(['c++','-std=c++17','-I',str(m.ROOT/'firmware/pico_robot/include'),str(code),'-o',str(binary)],check=True,capture_output=True)
        subprocess.run([str(binary)],check=True)


if __name__=='__main__':unittest.main()
