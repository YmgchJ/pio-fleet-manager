"""Offline tests only: no robot commands."""
import asyncio,copy,json,math,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
import pandas as pd
import rtau_plan as m
from experiment_sequence import ExperimentSequenceController

class RtauPlanTests(unittest.TestCase):
 def setUp(self):
  td=tempfile.TemporaryDirectory();self.addCleanup(td.cleanup);self.root=Path(td.name)
  self.seq=self.root/'seq.yaml';self.params=self.root/'params.yaml';self.exp=self.root/'exp';self.exp.mkdir()
  self.ctrl=ExperimentSequenceController(self.seq,self.exp,Mock(),lambda ids:[])
 def choose(self,pid,sid=None):return m.prepare(pid,self.seq,self.params,self.root/'backups',sid,self.exp)
 def fixture(self,kind='C',dead=None,locked=None):
  self.choose(kind+'_calibration');plan=self.ctrl._load_plan(None);d=self.exp/('sequence_'+kind);d.mkdir();sid='upload_'+kind
  (d/'sequence_plan.json').write_text(json.dumps(dict(plan=plan,sequence_id='cal_'+kind)))
  rows=[]
  for aid in m.AGENTS:
   for k in range(3000):
    t=k*.02;rows.append(dict(agent_id=aid,micros32=int(t/256e-6),a0=int((t*(3 if aid==m.REF else 2.9)*math.pi%(2*math.pi))*255/(2*math.pi)),a1=147,a2=5 if aid==dead else (150+(k%3)) if aid==locked else int(140+20*math.sin(t*(3 if aid==m.REF else 2.9)*math.pi)+(k*7919%5)-2)))
  csv=d/'data.csv';pd.DataFrame(rows).to_csv(csv,index=False)
  events=[dict(agent_id=a,event='UPLOAD_DONE',interaction_path=m.INTERACTION_PATH,kappa=0.,ina_ready=1,dual_fault=0,dual_cal='cal_'+kind,servo_center=110.,servo_amplitude=75.,records=3000,trial_start_micros24_all='0') for a in m.AGENTS]
  (d/'sequence_status.json').write_text(json.dumps(dict(status='completed',event_log=events,final_upload=dict(session_id=sid,merged_csv=str(csv),log_end={str(a):dict(ok=True,records=3000) for a in m.AGENTS}))))
  return d,sid
 def robots(self,p,applied=True):
  ref=p['sync_params_snapshot']['dual_controller']['calibration'];out=[]
  for a in m.AGENTS:
   rr=ref['agents'][str(a)]['current']
   out.append(dict(id=a,ip='127.0.0.1',paused=1,params=1,mode='precalibrated_two_sensor',interaction_path=m.INTERACTION_PATH,build=m.build_id(),dual_cal=ref['calibration_id'],dual_cal_ready=1,dual_cur_c=rr['corrected_center_mA'],dual_cur_d=rr['width_mA'],kappa=1. if applied else 0.,dual_configured=int(applied),dual_fault=0,dual_profile=p['research_plan']['dual_profile']))
  return out
 def test_presets_load(self):
  for kind in 'AC':
   self.choose(kind+'_calibration');p=self.ctrl._load_plan(None)
   self.assertEqual((p['kappa'],p['trial_duration_ms'],p['sequence_log_hz']),(0,60000,50))
 def test_tau_and_lock_blocks(self):
  d,sid=self.fixture('C')
  self.choose('C_tau10',sid);p=self.ctrl._load_plan(None)
  self.assertEqual((p['kappa'],p['trial_duration_ms'],p['sequence_log_hz'],len(p['phase_labels'])),(1,60000,25,10))
  diffs=[math.degrees(math.remainder(x,math.tau)) for x in p['phase_differences_rad']]
  self.assertEqual([round(x) for x in diffs],m.TAU_ANGLES)          # psi = phi13 - phi12
  self.assertTrue(all(abs(o-3*math.pi)<1e-9 for o in p['sync_params_snapshot']['omega_by_agent'].values()))
  m.validate_targets(self.robots(p),p);m.validate_targets(self.robots(p,False),p,require_applied=False)
  with self.assertRaises(ValueError):m.validate_targets(self.robots(p,False),p)
  for blk,n in [('lock_base7',7),('lock_extra6',6)]:
   self.choose('C_'+blk,sid);p=self.ctrl._load_plan(None)
   self.assertEqual((p['kappa'],p['trial_duration_ms'],p['sequence_log_hz'],len(p['phase_labels'])),(1,120000,25,n))
 def test_wrong_calibration_kind_and_mutation(self):
  d,sid=self.fixture('C')
  dA,sidA=self.fixture('A') if False else (None,None)
  self.choose('C_tau10',sid);p=self.ctrl._load_plan(None)
  bad=copy.deepcopy(p);bad['sync_params_snapshot']['dual_controller']['profile']='rtau_A'
  with self.assertRaises(ValueError):m.validate(bad)
  robots=self.robots(p);robots[0]['dual_cal']='rebooted'
  with self.assertRaises(ValueError):m.validate_targets(robots,p)
 def test_A_needs_no_calibration(self):
  for blk,n in [('tau10',10),('lock_base7',7),('lock_extra6',6)]:
   self.choose('A_'+blk);p=self.ctrl._load_plan(None);self.assertEqual(len(p['phase_labels']),n)
   ref=p['sync_params_snapshot']['dual_controller']['calibration'];self.assertEqual(ref['calibration_id'],m.NOCAL_ID)
   rob=self.robots(p);m.validate_targets(rob,p)
  import yaml
  from sync_params import build_param_payload
  self.assertIn('dual_cal:'+m.NOCAL_ID,build_param_payload(m.PARTNER,yaml.safe_load(self.params.read_text())))
  with self.assertRaises(ValueError):self.choose('C_tau10')
 def test_dead_bend_sensor_rejects_calibration(self):
  d,sid=self.fixture('C',dead=m.PARTNER)
  with self.assertRaises(ValueError) as cm:m.estimate(d)
  self.assertIn(f'ID{m.PARTNER}',str(cm.exception))
  self.assertEqual([r['session_id'] for r in m.calibrations(self.exp)],[])
  with self.assertRaises(ValueError):self.choose('C_tau10',sid)
 def test_small_but_stroke_locked_bend_is_accepted_locked_joint_rejected(self):
  d,sid=self.fixture('A');self.assertTrue(all(v['bend']['ok'] for v in m.estimate(d)['agents'].values()))
  t2=RtauPlanTests('test_presets_load');t2.setUp();d2,_=t2.fixture('A',locked=m.PARTNER)
  with self.assertRaises(ValueError):m.estimate(d2)
 def test_params_carry_profile_and_calibration(self):
  import yaml
  from sync_params import build_param_payload
  d,sid=self.fixture('C');self.choose('C_tau10',sid)
  params=yaml.safe_load(self.params.read_text())
  for aid in m.AGENTS:
   payload=build_param_payload(aid,params)
   self.assertIn('dual_profile:rtau_C',payload);self.assertIn('dual_cal:cal_C',payload)
   center=params['current_observer']['by_agent'][str(aid)]['center_mA']
   self.assertIn(f'cur_center:{center:.6f}',payload);self.assertLess(len(payload.encode()),1024)
  self.choose('C_calibration');params=yaml.safe_load(self.params.read_text())
  self.assertNotIn('dual_cal:',build_param_payload(12,params))
 def test_arm_command_names_partner(self):
  self.choose('C_calibration');p=self.ctrl._load_plan(None)
  for aid in m.AGENTS:
   cmd=self.ctrl.build_arm_command('seqX',1,p['phase_labels'][0],p['phase_differences_rad'][0],len(p['phase_labels']),aid,p)
   self.assertIn(f',partner_id:{m.PARTNER}',cmd);self.assertIn('partner_omegas:',cmd);self.assertLess(len(cmd.encode()),1024)
 def test_identification_preset(self):
  self.choose('ident_x3');p=self.ctrl._load_plan(None)
  self.assertEqual((p['kappa'],p['trial_duration_ms'],p['sequence_log_hz'],len(p['phase_labels'])),(0,140000,50,3))
  self.assertEqual(p['agent_ids'],list(m.AGENTS))
  self.assertTrue(all(abs(o-2.9*math.pi)<1e-6 for o in p['partner_omegas_rad']))
  cmd=self.ctrl.build_arm_command('seqI',1,p['phase_labels'][0],p['phase_differences_rad'][0],3,m.PARTNER,p)
  self.assertIn(f',partner_id:{m.PARTNER}',cmd)
 def test_apply_sends_profile(self):
  import server
  d,sid=self.fixture('C');self.choose('C_tau10',sid);p=self.ctrl._load_plan(None)
  self.ctrl.target_provider=lambda ids:self.robots(p,False)
  with patch.object(server,'sequence_controller',self.ctrl),patch.object(server.socket,'socket'),patch.object(server,'_send_udp',return_value=True) as send:
   asyncio.run(server.apply_rtau_profile());self.assertEqual(send.call_count,2)
   for call in send.call_args_list:self.assertIn(b'DUAL_CONFIG,profile:rtau_C,cal:cal_C,',call.args[1])

if __name__=='__main__':unittest.main()
