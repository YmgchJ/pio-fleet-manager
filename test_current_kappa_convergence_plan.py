import asyncio,copy,json,math,unittest,subprocess
from unittest.mock import Mock,patch
import yaml
import current_kappa_convergence_plan as gain
import current_offset_plan as offset
from test_current_convergence_plan import ConvergenceTests
from test_current_zopt_13point import Current13Tests
from experiment_sequence import SequenceValidationError
from sync_params import build_param_payload
import server


class GainTests(unittest.TestCase):
    setUp=ConvergenceTests.setUp

    def fixture(self):
        d,raw=ConvergenceTests.fixture(self)
        gain.prepare(gain.CAL_PRESET,self.seq,self.params,self.root/'backups')
        plan=self.ctrl._load_plan(None);(d/'sequence_plan.json').write_text(json.dumps({'plan':plan}))
        return d,raw

    def choose(self,pid,sid=None):
        # Used by the inherited calibration fixture only.
        import current_convergence_plan as base
        return base.prepare(pid,self.seq,self.params,self.root/'backups',sid,self.exp)

    def test_five_gains_one_calibration_fixed_controls_and_arm_payloads(self):
        d,raw=self.fixture();observers=[]
        with patch.object(offset,'RAW',raw):
            ref=gain.estimate(d)
            for pid,k in zip(gain.LOCK_PRESETS,gain.GAINS):
                gain.prepare(pid,self.seq,self.params,self.root/'backups','newcal',self.exp)
                plan=self.ctrl._load_plan(None);p=plan['sync_params_snapshot'];observers.append(p['current_observer'])
                self.assertEqual((plan['kappa'],p['kappa'],plan['trial_duration_ms'],plan['feedback_start_ms'],plan['sequence_log_hz']),(k,k,120000,10000,25))
                self.assertEqual(len(plan['phase_labels']),1);self.assertEqual(plan['research_plan']['initial_phase_degrees'],[150])
                a=plan['trial_phase_offsets_rad'];self.assertAlmostEqual((a['13'][0]-a['12'][0])%math.tau,math.radians(150))
                self.assertAlmostEqual(plan['phase_differences_rad'][0]%math.tau,math.radians(150))
                for aid in [12,13]:
                    command=self.ctrl.build_arm_command('test',1,plan['phase_labels'][0],plan['phase_differences_rad'][0],1,aid,plan)
                    self.assertIn(f'kappa:{k}',command);self.assertLess(len(command),1024)
                    self.assertLess(len(build_param_payload(aid,p)),1024)
                rows=Current13Tests.statuses(self,plan)
                for row in rows:row['kappa']=k
                self.ctrl.target_provider=lambda ids:rows
                self.assertEqual(len(self.ctrl._validate_targets([12,13],plan)),2)
                rows[0]['interaction_path']='current_50hz_ma5_rolling_p10_p90'
                with self.assertRaises(SequenceValidationError):self.ctrl._validate_targets([12,13],plan)
            self.assertTrue(all(o==observers[0] for o in observers))

    def test_missing_calibration_and_tampering_are_rejected(self):
        with self.assertRaises(ValueError):gain.prepare(gain.LOCK_PRESETS[0],self.seq,self.params,self.root/'backups','old',self.exp)
        d,raw=self.fixture()
        with patch.object(offset,'RAW',raw):
            gain.prepare(gain.LOCK_PRESETS[-1],self.seq,self.params,self.root/'backups','newcal',self.exp)
            original=yaml.safe_load(self.params.read_text())
            for key in ['center','clip','kappa','Z']:
                bad=copy.deepcopy(original)
                if key=='center':bad['current_observer']['by_agent']['12']['center_mA']+=1
                elif key=='clip':bad['current_observer']['clip']=True
                elif key=='kappa':bad['kappa']=10
                else:bad['zopt_profile']='cur_zopt_60mm_single01'
                self.params.write_text(yaml.safe_dump(bad))
                with self.subTest(key=key),self.assertRaises(SequenceValidationError):self.ctrl._load_plan(None)
            self.params.write_text(yaml.safe_dump(original))
            (d/'data.csv').write_text((d/'data.csv').read_text()+'\n')
            with self.assertRaises(SequenceValidationError):self.ctrl._load_plan(None)

    def test_api_busy_guard_ota_and_global_start_guard(self):
        gain.prepare(gain.CAL_PRESET,self.seq,self.params,self.root/'backups')
        self.assertIn('/api/experiment/current-kappa-plan',{r.path for r in server.app.routes})
        ctrl=Mock();ctrl.ACTIVE_STATES={'running'};ctrl.get_status.return_value={'status':'awaiting_upload'}
        with patch.object(server,'sequence_controller',ctrl),patch.object(gain,'prepare') as prepare:
            with self.assertRaises(server.HTTPException):asyncio.run(server.select_current_kappa_preset(server.CurrentOffsetPresetRequest(preset_id=gain.CAL_PRESET)))
            prepare.assert_not_called()
        with patch.object(server,'_sequence_config_path',return_value=self.seq):
            self.assertEqual(server._pio_ota_env_name(),'ota')
            with self.assertRaises(server.HTTPException):asyncio.run(server.send_global_command(server.GlobalCommandRequest(command='START')))

    def test_autonomous_five_gain_sequence_and_old_fw_rejection(self):
        d,raw=self.fixture()
        with patch.object(offset,'RAW',raw):
            gain.prepare(gain.AUTO_PRESET,self.seq,self.params,self.root/'backups','newcal',self.exp)
            plan=self.ctrl._load_plan(None)
            self.assertEqual(plan['trial_kappas'],[1,2,5,10,20]);self.assertEqual(plan['research_plan']['initial_phase_degrees'],[150]*5)
            self.assertEqual(plan['research_plan']['expected_records_per_agent'],15000)
            for aid in [12,13]:
                command=self.ctrl.build_arm_command('test',1,plan['phase_labels'][0],plan['phase_differences_rad'][0],5,aid,plan)
                self.assertIn('kappas:1;2;5;10;20',command);self.assertIn('total_trials:5',command);self.assertLess(len(command),1024)
            rows=Current13Tests.statuses(self,plan);self.ctrl.target_provider=lambda ids:rows
            with self.assertRaisesRegex(SequenceValidationError,'試行別κ'):self.ctrl._validate_targets([12,13],plan)
            for row in rows:row['seq_kappas']=1
            self.assertEqual(len(self.ctrl._validate_targets([12,13],plan)),2)
            bad=yaml.safe_load(self.seq.read_text());bad['trial_kappas']=[1,2,5,10,10];self.seq.write_text(yaml.safe_dump(bad))
            with self.assertRaises(SequenceValidationError):self.ctrl._load_plan(None)

    def test_native_gain_schedule_values_and_invalid_lists(self):
        source=self.root/'schedule.cpp';binary=self.root/'schedule'
        source.write_text('''#include <cassert>
#include "sequence_gain_schedule.h"
int main(){sequence_gain::Schedule<6> s;
assert(s.parse("1;2;5;10;20",5));float gains[]={1,2,5,10,20};
for(int trial=1;trial<=5;trial++)assert(s.at(trial,0)==gains[trial-1]);
for(const char* bad:{"1;2;5;10","1;2;5;10;20;30","1;2;5;10;nan","1;2;5;10;-1","1;2;5;10;101","1;2;5;10;20junk"})assert(!s.parse(bad,5));
sequence_gain::Schedule<6> legacy;assert(legacy.at(1,7)==7);assert(legacy.at(5,7)==7);
}'''.replace('#include <cassert>','#include <cassert>\n#include <initializer_list>'))
        subprocess.run(['c++','-std=c++17','-I',str(gain.ROOT/'firmware/pico_robot/include'),str(source),'-o',str(binary)],check=True,capture_output=True)
        subprocess.run([str(binary)],check=True)

if __name__=='__main__':unittest.main()
