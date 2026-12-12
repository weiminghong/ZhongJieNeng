"""Synthetic timing, target and direction checks for the offline candidate."""
import unittest
from datetime import datetime, timedelta, timezone

import numpy as np
from cecep_console.energy_predeclaration_direction import DAYS, from_inputs, forecast
from cecep_console.energy_joint_contract import PROTOCOL, DAY_CONTEXT


class DirectionTests(unittest.TestCase):
    def setUp(self):
        self.day = '2025-12-31'
        self.origin = datetime(2025,12,30,12,tzinfo=timezone.utc)
        self.cut = self.origin.isoformat()
        self.x = np.ones((DAYS,24,3))*90
        self.y = np.tile([1., -1.], (DAYS-2)*12+6)
        self.q = np.full(24,-1.)
        self.lo = np.full(24,-3.)
        self.hi = np.full(24,2.)

    def test_known_hour_pattern_and_non_crossing_native_interval(self):
        self.hi[0] = -.5
        signals = forecast(self.day,self.cut,self.x,self.y,self.q,self.lo,self.hi)
        self.assertEqual(signals['signals'][:5],[-1,-1,1,-1,1])
        self.assertEqual(signals['native_direction'],[-1]*24)
        self.assertFalse(signals['quantity_or_price_changed'])
        self.q[9]=1.
        adjusted = forecast(self.day,self.cut,self.x,self.y,self.q,self.lo,self.hi)
        self.assertEqual(adjusted['method'],'hour_and_day')
        self.assertEqual(adjusted['signals'][:5],[-1,-1,1,-1,1])

    def test_future_observation_or_missing_renewable_forecast_is_rejected(self):
        with self.assertRaises(ValueError):
            forecast(self.day,self.cut,self.x,np.append(self.y,0),self.q,self.lo,self.hi)
        self.x[-1,20,1] = float('nan')
        with self.assertRaises(ValueError):
            forecast(self.day,self.cut,self.x,self.y,self.q,self.lo,self.hi)

    def test_no_intraday_reuse_timestamp_shift_or_changed_target_history(self):
        native = dict(horizon=36, indices=list(range(12,36)), horizon_start=self.cut,
                      role='price_predeclaration',protocol=PROTOCOL,target_context=self.y[-DAY_CONTEXT:])
        points = [dict(start=(self.origin+timedelta(hours=h)).isoformat(),raw=-1.,
                       raw_lower=-3.,raw_upper=1.,value=200.) for h in range(36)]
        one = from_inputs(self.day,native,points,self.x,self.y)
        self.assertEqual(one['native_direction'],[-1]*24)
        with self.assertRaises(ValueError):
            from_inputs(self.day,dict(native,role='price_update'),points,self.x,self.y)
        with self.assertRaises(ValueError):
            from_inputs(self.day,native,points[1:]+points[:1],self.x,self.y)
        with self.assertRaises(ValueError):
            from_inputs(self.day,native,points,self.x,-self.y)
