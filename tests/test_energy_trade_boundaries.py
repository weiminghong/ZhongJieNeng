import unittest
from datetime import datetime,timedelta,timezone
from cecep_console.energy_adoption_scope import preview
from cecep_console.energy_simulation_effects import adoption_window
from cecep_console.energy_trade_scope import scaled,micros
from cecep_console.energy_trade_orders import offer
from cecep_console.energy_trade_execution import minor_units


class Boundaries(unittest.TestCase):
    def test_hour_zero_survives_real_prior_decision(self):
        zero=datetime(2025,12,31,tzinfo=timezone.utc)
        points=[dict(start=(zero+timedelta(hours=n)).isoformat(),pv=0,price=0) for n in range(24)]
        plan=dict(points=points,purpose='day_ahead',id='isolated',coverage_start=zero.isoformat(),
                  cutoff_at=(zero-timedelta(hours=6)).isoformat())
        self.assertEqual(preview(plan,None)['count'],24)
        plan['simulation']=dict(current_business_time=zero.isoformat())
        self.assertEqual(preview(plan,None)['count'],23)
        self.assertEqual(preview(plan,None)['starts'][0],points[1]['start'])

    def test_dst_and_equivalent_instants(self):
        first='2025-11-02T01:00:00-07:00'
        second='2025-11-02T01:00:00-08:00'
        self.assertEqual(micros(second)-micros(first),3600000000)
        rows=[dict(start=x,pv=0,price=0,updated_pv=0) for x in [first,second]]
        self.assertEqual(adoption_window(rows,'intraday','2025-11-02T08:00:00Z')['starts'],[second])

    def test_decimal_and_signed_line_rounding(self):
        for v in ('0.0000001','-0.01','1e6','9223372036854.775808','0.000000000001',None,0.1):
            with self.assertRaises(ValueError):scaled(v)
        self.assertEqual(scaled('9223372036854.775807'),2**63-1)
        self.assertEqual([minor_units(x) for x in (-5000000000,0,5000000000)],[-1,0,1])

    def test_signed_offer_steps(self):
        terms=dict(resource_kind='physical')
        row=dict(offer=dict(currency='USD',quantity_mwh='2',bands=[
            dict(quantity_mwh='1',price='-5'),dict(quantity_mwh='1',price='0')]))
        self.assertEqual(offer(row,terms)['quantity_wh'],2000000)
        with self.assertRaises(ValueError):offer(row,dict(resource_kind='financial'))
        row['offer']['quantity_mwh']='3'
        with self.assertRaises(ValueError):offer(row,terms)
