import asyncio,copy,math,subprocess,tempfile,time,unittest
from pathlib import Path
from unittest.mock import Mock,patch
import yaml
import flex_rolling_convergence_plan as r
from experiment_sequence import ExperimentSequenceController,SequenceValidationError
from sync_params import build_param_payload,parse_param_payload
import server


class RollingFlexTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.seq=self.root/'s.yaml';self.params=self.root/'p.yaml'
        self.controller=ExperimentSequenceController(self.seq,self.root/'experiments',Mock(),lambda ids:[])

    def plan(self,pid=None):
        r.prepare(pid or r.PRESETS[0],self.seq,self.params,self.root/'backups');return self.controller._load_plan(None)

    def targets(self,plan):
        p=plan['sync_params_snapshot'];rows=[]
        for aid in [12,13]:
            row=dict(id=aid,ip='127.0.0.1',paused=1,params=1,src=0,zmode=1,mode='selectable',flex_used=1,kappa=1,omega=3*math.pi,
                interaction_path=r.PATH,f_fixed=0,f_window=1000,f_clip=1,f_hz=500,f_adc=650,flex_status_timestamp=time.time(),
                p_n=10,p_tau=0,s_center=110,s_amplitude=75,p_a0=p['prc_a0'])
            for n in range(1,11):
                for v in ['a','b']:row[f'p_{v}{n}']=p[f'prc_{v}{n}']
            rows.append(row)
        return rows

    def test_all_five_sets_match_archived_current_conditions_and_power(self):
        import json
        for pid in r.PRESETS:
            plan=self.plan(pid);meta=plan['research_plan'];p=plan['sync_params_snapshot'];ref=json.loads((r.ROOT/meta['current_reference_plan']).read_text())['plan']
            for field in ['trial_duration_ms','feedback_start_ms','sequence_log_hz','first_start_delay_ms','inter_trial_pause_ms','trial_phase_offsets_rad','phase_labels','kappa']:
                self.assertEqual(plan[field],ref[field])
            for field in ['center','amplitude','feedback_tau','kappa','kappa_init']:self.assertEqual(p[field],ref['sync_params_snapshot'][field])
            self.assertAlmostEqual(r.power(p),math.pi,places=12);self.assertLess(abs(r.power(p,True)-math.pi),1e-5)
            self.assertEqual(sorted(meta['initial_phase_degrees']),[-150,-90,-30,30,90,150]);self.assertEqual(meta['convergence_reference'],'zero_phase')
            for a,b,angle in zip(plan['trial_phase_offsets_rad']['12'],plan['trial_phase_offsets_rad']['13'],meta['initial_phase_degrees']):
                self.assertAlmostEqual(math.atan2(math.sin(b-a),math.cos(b-a)),math.radians(angle))
            payload=build_param_payload(12,p);self.assertLess(len(payload),1024);self.assertEqual(parse_param_payload(payload)['flex_fixed'],0)
            self.assertNotIn('cur_width:',payload)

    def test_mismatched_runtime_pipeline_and_high_harmonics_are_rejected(self):
        plan=self.plan();rows=self.targets(plan);self.controller.target_provider=lambda ids:rows
        good=self.controller._validate_targets([12,13],plan);self.assertEqual(good[0]['f_window'],1000)
        for key,value in [('interaction_path','flex_500hz_log_a2_fixed_affine'),('f_fixed',1),('f_window',100),('f_clip',0),('p_a10',.1),('f_adc',4095),('flex_status_timestamp',0)]:
            wrong=copy.deepcopy(rows);wrong[0][key]=value;self.controller.target_provider=lambda ids,w=wrong:w
            with self.subTest(key=key),self.assertRaises(SequenceValidationError):self.controller._validate_targets([12,13],plan)

    def test_config_tampering_and_current_rolling_are_rejected(self):
        plan=self.plan();raw=yaml.safe_load(self.params.read_text());raw['flex_observer']['window_samples']=100
        self.params.write_text(yaml.safe_dump(raw))
        with self.assertRaises(SequenceValidationError):self.controller._load_plan(None)
        current=copy.deepcopy(plan['sync_params_snapshot']);current['current_only']=True;current['feedback_source']='current'
        with self.assertRaises(ValueError):build_param_payload(12,current)

    def test_api_registration_busy_guard_and_start_all_guard(self):
        self.plan();paths={v.path for v in server.app.routes};self.assertIn('/api/experiment/flex-rolling-convergence-plan',paths)
        ctrl=Mock();ctrl.ACTIVE_STATES={'running'};ctrl.get_status.return_value={'status':'awaiting_upload'}
        with patch.object(server,'sequence_controller',ctrl),patch.object(r,'prepare') as prepare:
            with self.assertRaises(server.HTTPException):asyncio.run(server.select_flex_rolling_convergence_preset(server.FlexConvergenceRequest(preset_id=r.PRESETS[0])))
            prepare.assert_not_called()
        with patch.object(server,'_sequence_config_path',return_value=self.seq):
            self.assertEqual(server._pio_ota_env_name(),'ota_flex_fb')
            with self.assertRaises(server.HTTPException):asyncio.run(server.send_global_command(server.GlobalCommandRequest(command='START')))

    def test_actual_native_p10_p90_and_clip(self):
        # Compile the production order-statistic routine and exact normalize()
        # function, checking a known distribution, a shifted window and bounds.
        firmware=r.ROOT/'firmware/pico_robot';source=(firmware/'src/main.cpp').read_text()
        start=source.index('float normalize(float value, float lower, float upper) {');opening=source.index('{',start);depth=1;end=opening+1
        while depth:
            depth+=int(source[end]=='{')-int(source[end]=='}');end+=1
        code=self.root/'native.cpp';binary=self.root/'native'
        code.write_text('#include <cassert>\n#include <cmath>\n#include "calculateTrimmedMean.h"\n'+source[start:end]+'''\nint main(){
 std::vector<int> x(1000);for(int i=0;i<1000;i++)x[i]=i;
 auto a=calculateTrimmedMean(x,1000);float lo=std::get<0>(a),hi=std::get<1>(a);
 assert(std::fabs(lo-100.f/4095)<1e-7);assert(std::fabs(hi-900.f/4095)<1e-7);
 assert(std::fabs(normalize(500.f/4095,lo,hi))<1e-6);
 assert(normalize(0,lo,hi)==-.5f);assert(normalize(1,lo,hi)==.5f);
 for(int i=0;i<100;i++)x[i]=4095;
 auto b=calculateTrimmedMean(x,1000);assert(std::fabs(std::get<0>(b)-200.f/4095)<1e-7);assert(std::get<1>(b)==1.f);
}''')
        subprocess.run(['c++','-std=c++17','-I',str(firmware/'include'),str(code),str(firmware/'src/calculateTrimmedMean.cpp'),'-o',str(binary)],check=True,capture_output=True)
        subprocess.run([str(binary)],check=True)


if __name__=='__main__':unittest.main()
