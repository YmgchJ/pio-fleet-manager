import copy
from unittest.mock import patch
from test_current_kappa_convergence_plan import GainTests
from test_current_zopt_13point import Current13Tests
import current_kappa_convergence_plan as gain
import current_offset_plan as offset
from experiment_sequence import SequenceValidationError
from sync_params import build_param_payload

class RawGainTests(GainTests):
    def test_raw_five_gain_calibration_and_target_isolation(self):
        d,raw=self.fixture()
        with patch.object(offset,'RAW',raw):
            gain.prepare(gain.RAW_PRESET,self.seq,self.params,self.root/'backups','newcal',self.exp)
            plan=self.ctrl._load_plan(None)
            self.assertEqual(plan['trial_kappas'],[1,2,5,10,20])
            self.assertEqual(plan['research_plan']['id'],gain.RAW_ID)
            self.assertEqual(plan['sync_params_snapshot']['current_observer']['ma_samples'],1)
            self.assertIn('cur_ma:1',build_param_payload(12,plan['sync_params_snapshot']))
            ref=gain.estimate(d)
            _,expected=gain.with_calibration(gain.AUTO_PRESET,ref)
            expected['current_observer']['ma_samples']=1
            self.assertEqual({k:plan['sync_params_snapshot'][k] for k in expected},expected)
            rows=Current13Tests.statuses(self,plan)
            for row in rows:row['seq_kappas']=1
            self.ctrl.target_provider=lambda ids:rows
            with self.assertRaises(SequenceValidationError):self.ctrl._validate_targets([12,13],plan)
            for row in rows:row['interaction_path']='current_50hz_raw_fixed_affine'
            self.assertEqual(len(self.ctrl._validate_targets([12,13],plan)),2)
            for path in ['current_50hz_ma5_rolling_p10_p90','current_50hz_ma5_fixed_affine']:
                rows[0]['interaction_path']=path
                with self.assertRaises(SequenceValidationError):self.ctrl._validate_targets([12,13],plan)
            normal=copy.deepcopy(expected);normal['current_observer']['ma_samples']=5
            self.assertIn('cur_ma:5',build_param_payload(12,normal))
