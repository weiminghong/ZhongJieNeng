"""Reference-rule contracts use explicit software fixtures, not enterprise evidence."""
import json
import sqlite3
import unittest

from tests import test_energy_workflow as fixtures
from cecep_console import energy_strategies as strategies
from cecep_console.energy_store import opened, encoded, ident, now


def definition():
    return {"objective": "核对固定量价研究参考", "decision_variables": ["pv", "price"], "triggers": ["选择同一固定预测与时间范围"],
            "constraints": ["不产生正式申报或收益"], "missing": [], "next_actions": ["人工核对共同实绩后另存意见"]}


def strategy_body(f, **changes):
    return {"source_id": f.sid, "name": "显式软件测试采用规则", "origin": "research_reference", "purpose": "intraday", "program": "identity_reference",
            "definition": definition(), "parameters": {}, "basis": {"kind": "technical_contract", "description": "显式恒等采用程序测试，不是业务效果证明"}, **changes}


def enterprise_fixture(f):
    """Add a separate declared test source; never relabel original CAISO columns."""
    import csv
    from copy import deepcopy
    from cecep_console.energy_imports import import_original
    with (f.root/'source.csv').open(encoding='utf-8', newline='') as file:
        rows = list(csv.reader(file))
    headers = rows[0]+['test_enterprise_pv','test_enterprise_price']
    values = [row+[str(30+i),str(12+i)] for i,row in enumerate(rows[1:])]
    f.write_csv('enterprise_source.csv',headers,values)
    handoff = deepcopy(f.handoff);data = handoff['datasets'][0];data['relative_path']='enterprise_source.csv';data['sha256']=f.sha('enterprise_source.csv')
    for key,name,unit in [('test_enterprise_pv','显式夹具企业功率预测','MW'),('test_enterprise_price','显式夹具企业价格预测','美元/MWh')]:
        data['fields'].append(dict(key=key,name=name,unit=unit,group='forecast',role='enterprise_forecast',origin='enterprise',enterprise_name='显式测试企业',product='explicit_software_fixture'))
    handoff['source_name']='显式企业软件夹具，不是真实电厂资料';hp=f.root/'enterprise_handoff.json';hp.write_text(encoded(handoff),encoding='utf-8');f.sid=import_original(hp,f.db)['source_id'];f.body=f.scope('2025-01-01')
    policy = {'role':'enterprise_policy','verified':True,'enterprise_name':'显式测试企业','program':'identity_reference','program_version':'1.0','parameters':{}}
    forecast = {'role':'enterprise_forecast','verified':True,'enterprise_name':'显式测试企业','forecast_fields':['test_enterprise_pv','test_enterprise_price']}
    with opened(f.db,write=True) as c:
        for oid,contract in [('fixture-enterprise-policy',policy),('fixture-enterprise-forecast',forecast)]:
            c.execute('INSERT INTO energy_document VALUES(?,?,?,?,?,?,?)',(oid,f.sid,'fixture-knowledge-'+oid,'model_contract','CAISO','2024-01-01T00:00:00+00:00',encoded(contract)))
    return {'power_field':'test_enterprise_pv','price_field':'test_enterprise_price','document_id':'fixture-enterprise-forecast'}


class StrategyTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow();self.f.setUp();self.actor='test:strategy-author'
    def tearDown(self):self.f.tearDown()

    def test_empty_parameters_and_idempotent_version(self):
        body=strategy_body(self.f);result=strategies.register_strategy(self.f.db,body,self.actor,'strategy-key')
        self.assertEqual(strategies.register_strategy(self.f.db,body,self.actor,'strategy-key'),result)
        saved=strategies.get_strategy(self.f.db,result['strategy_id']);self.assertEqual(saved['parameters'],{});self.assertEqual(saved['version'],1)
        with self.assertRaises(ValueError):strategies.register_strategy(self.f.db,body,'other-author','strategy-key')
        next_body={**body,'parent_id':saved['id'],'name':'明确新目的的后续版本'};next_id=strategies.register_strategy(self.f.db,next_body,self.actor,'next-key')['strategy_id'];self.assertEqual(strategies.get_strategy(self.f.db,next_id)['version'],2)
        with self.assertRaisesRegex(ValueError,'后续版本'):strategies.register_strategy(self.f.db,next_body,self.actor,'stale-key')

    def test_reject_unknown_formula_and_hidden_defaults(self):
        for change in ({'program':'eval_expression'},{'parameters':{'ratio':.8}},{'formula':'pv*1.1'},{'definition':{**definition(),'decision_variables':[{}]}},{'source_id':{}},{'basis':{'kind':'saved_plan','description':'错误关联参数软件测试','plan_id':{}}}):
            with self.assertRaises(ValueError):strategies.register_strategy(self.f.db,strategy_body(self.f,**change),self.actor,'reject-'+str(len(str(change))))
        with self.assertRaises(ValueError):strategies.register_strategy(self.f.db,strategy_body(self.f,program='bounded_reference'),self.actor,'empty-bounds')

    def test_explicit_bounds_preserve_zero_and_negative_price(self):
        parameters={'pv_min':{'value':0,'unit':'MW','basis':'明确软件假设下界','kind':'assumption'},'pv_max':{'value':5,'unit':'MW','basis':'明确软件假设上界','kind':'assumption'}}
        oid=strategies.register_strategy(self.f.db,strategy_body(self.f,program='bounded_reference',parameters=parameters),self.actor,'explicit-bounds')['strategy_id'];s=strategies.get_strategy(self.f.db,oid)
        points=[{'start':'s','end':'e','pv':-1,'price':-20},{'start':'x','end':'y','pv':8,'price':None}];result=strategies.apply_strategy(s,points)
        self.assertEqual([p['pv'] for p in result],[0,5]);self.assertEqual(result[0]['price'],-20);self.assertEqual(points[0]['pv'],-1)

    def test_nonfinite_and_unproved_document_parameters_rejected(self):
        for value in (float('nan'),float('inf'),True):
            params={'pv_max':{'value':value,'unit':'MW','basis':'显式错误参数测试','kind':'assumption'}}
            with self.assertRaises(ValueError):strategies.register_strategy(self.f.db,strategy_body(self.f,program='bounded_reference',parameters=params),self.actor,'bad-finite')
        params={'pv_max':{'value':5,'unit':'MW','basis':'只有文字声称的确认','kind':'documented'}}
        with self.assertRaisesRegex(ValueError,'绑定原文'):strategies.register_strategy(self.f.db,strategy_body(self.f,program='bounded_reference',parameters=params),self.actor,'unproved-param')

    def test_project_material_cannot_be_enterprise_policy(self):
        with opened(self.f.db,write=True) as c:c.execute('INSERT INTO energy_project_document VALUES(?,?,?,?,?)',('project-doc',self.f.sid,'knowledge-fixture','显式项目书夹具',encoded({'role':'project_requirement'})))
        with self.assertRaisesRegex(ValueError,'企业制度'):strategies.register_strategy(self.f.db,strategy_body(self.f,origin='enterprise',project_document_id='project-doc',basis={'kind':'document','description':'引用项目要求，不是企业原策略'}),self.actor,'fake-enterprise')

    def test_enterprise_strategy_requires_matching_program_and_params(self):
        enterprise_fixture(self.f)
        body=strategy_body(self.f,origin='enterprise',document_id='fixture-enterprise-policy',basis={'kind':'document','description':'显式夹具经核验企业策略程序'})
        result=strategies.register_strategy(self.f.db,body,self.actor,'enterprise-policy');self.assertEqual(strategies.get_strategy(self.f.db,result['strategy_id'])['origin'],'enterprise')
        with self.assertRaisesRegex(ValueError,'程序和版本'):strategies.register_strategy(self.f.db,{**body,'program':'bounded_reference','parameters':{'pv_max':{'value':1,'unit':'MW','basis':'不属于原文的变更','kind':'documented'}}},self.actor,'not-original-policy')

    def test_list_is_independently_paginated_and_searchable(self):
        for i in range(7):strategies.register_strategy(self.f.db,strategy_body(self.f,name='软件研究规则'+str(i)),self.actor,'list-key-'+str(i))
        first=strategies.list_strategies(self.f.db,self.f.sid);self.assertEqual(len(first['items']),5);self.assertEqual(first['pages'],2)
        last=strategies.list_strategies(self.f.db,self.f.sid,page=99);self.assertEqual(last['page'],1);self.assertEqual(len(last['items']),2)
        self.assertEqual(strategies.list_strategies(self.f.db,self.f.sid,query='规则6')['total'],1)

    def test_database_records_and_program_versions_are_immutable(self):
        oid=strategies.register_strategy(self.f.db,strategy_body(self.f),self.actor,'immutable-rule')['strategy_id']
        with opened(self.f.db,write=True) as c:
            with self.assertRaises(sqlite3.IntegrityError):c.execute("UPDATE energy_strategy_version SET name='changed' WHERE id=?",(oid,))
        s=strategies.get_strategy(self.f.db,oid);s['program_version']='unavailable-future-version'
        with self.assertRaisesRegex(ValueError,'程序版本'):strategies.apply_strategy(s,[])


if __name__=='__main__':unittest.main()
