import unittest
from unittest.mock import patch
from cecep_console.energy_reassessment import reassess,enqueue
from cecep_console.energy_workflow import mutate
from cecep_console.knowledge_core import Access
from cecep_console.model_settings import ModelSettings
from tests import test_energy_workflow as fixtures

class ReassessmentTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow(methodName='runTest');self.f.setUp()
    def tearDown(self):self.f.tearDown()
    def test_new_analysis_reads_manual_values_and_preserves_original(self):
        first=self.f.plan();point=self.f.details(first)['points'][2]
        modified=mutate(self.f.db,'revise',first,{**self.f.body,'reason':'核对后人工改变参考','changes':[{'start':point['start'],'pv':25}]},self.f.actor,'reassessment-manual')['plan_id']
        original=self.f.details(modified)
        with patch('cecep_console.energy_agent.load_settings',return_value=ModelSettings()):
            result=reassess(self.f.db,modified,{**self.f.body,'reason':'按当前人工采用值重新核查'},self.f.actor,'reassess-current',Access(principal=self.f.actor))
        updated=self.f.details(result['plan_id'])
        self.assertEqual(updated['points'],original['points'])
        self.assertEqual(self.f.details(modified)['analysis'],original['analysis'])
        self.assertEqual(updated['analysis']['analysis_parent_plan_id'],modified)
        self.assertFalse(updated['analysis']['manual_revision'])
        self.assertFalse(any(w['rule']=='adopted_value_changed' for w in updated['analysis']['adopted_risk']['warnings']))
        self.assertTrue(any(w['rule']=='adopted_value_changed' for w in updated['analysis']['adopted_risk']['resolved']))
        self.assertTrue(updated['analysis']['counterfactual'])
        self.assertEqual(updated['analysis']['status'],'not_configured')
        self.assertTrue(any(f['kind']=='manual' and f['value']==25 for f in updated['evidence']))
        self.assertTrue(any(f['kind']=='adopted_risk' for f in updated['evidence']))
        self.assertIsNone(updated['archive'])
    def test_task_binding_rejects_new_scope_and_duplicate_key_rebind(self):
        pid=self.f.plan();body={k:self.f.body[k] for k in ('source_id','day','cutoff','mode','reason')}
        queued=enqueue(self.f.db,pid,body,self.f.actor,'reassess-enqueue')
        self.assertEqual(queued,enqueue(self.f.db,pid,body,self.f.actor,'reassess-enqueue'))
        with self.assertRaises(ValueError):enqueue(self.f.db,pid,{**body,'day':'2025-01-02'},self.f.actor,'bad-reassess-scope')

    def test_reassessment_preserves_explicit_selected_hour_after_multiple_edits(self):
        from cecep_console import energy_agent
        first=self.f.plan();points=self.f.details(first)['points']
        second=mutate(self.f.db,'revise',first,{**self.f.body,'reason':'第一次修改一个小时','changes':[{'start':points[2]['start'],'pv':25}]},self.f.actor,'selected-edit-one')['plan_id']
        third=mutate(self.f.db,'revise',second,{**self.f.body,'reason':'第二次修改不同小时','changes':[{'start':points[5]['start'],'pv':28}]},self.f.actor,'selected-edit-two')['plan_id']
        with patch('cecep_console.energy_agent.load_settings',return_value=ModelSettings()):
            result=reassess(self.f.db,third,{**self.f.body,'selected_start':points[5]['start'],'reason':'按当前选中小时核对整个版本'},self.f.actor,'selected-reassessment',Access(principal=self.f.actor))
        state=energy_agent.get_result(self.f.db,result['agent_run_id'],self.f.actor,Access(principal=self.f.actor))
        self.assertEqual(state['scope']['selected_start'],points[5]['start'])
        self.assertEqual(self.f.details(result['plan_id'])['points'],self.f.details(third)['points'])
        body={k:self.f.body[k] for k in ('source_id','day','cutoff','mode','reason')}
        with self.assertRaisesRegex(ValueError,'不属于'):
            enqueue(self.f.db,result['plan_id'],{**body,'selected_start':'2025-01-02T00:00:00Z'},self.f.actor,'outside-selected-hour')

    def test_archive_during_analysis_does_not_accept_a_new_child(self):
        from cecep_console import energy_agent
        first=self.f.plan();execute=energy_agent.execute
        def archived_while_running(*args,**kwargs):
            result=execute(*args,**kwargs)
            mutate(self.f.db,'archive',first,{**self.f.body,'reason':'显式隔离并发归档用例','confirmed':True},self.f.actor,'archive-during-analysis')
            return result
        with patch('cecep_console.energy_agent.load_settings',return_value=ModelSettings()),patch('cecep_console.energy_agent.execute',side_effect=archived_while_running):
            with self.assertRaisesRegex(ValueError,'研判期间已归档'):
                reassess(self.f.db,first,{**self.f.body,'reason':'核对并发归档保护'},self.f.actor,'racing-reassessment',Access(principal=self.f.actor))
        p=self.f.details(first);self.assertIsNotNone(p['archive']);self.assertEqual(len(p['versions']),1)

    def test_resolved_risk_still_preserves_the_fact_cited_by_analysis(self):
        from cecep_console import energy_agent
        first=self.f.plan();point=self.f.details(first)['points'][2]
        modified=mutate(self.f.db,'revise',first,{**self.f.body,'reason':'显式软件用例：核对解除后的引用','changes':[{'start':point['start'],'pv':25}]},self.f.actor,'cited-risk-edit')['plan_id']
        original_execute=energy_agent.execute;input_fact={}
        def fixture_report(*args,**kwargs):
            result=original_execute(*args,**kwargs)
            fact=next(f for f in result['evidence'] if f.get('kind')=='adopted_risk' and f['name']=='采用值已变更，分析待复核')
            input_fact.update(fact)
            item={'title':'核对采用值变更','text':'研判输入包含采用值待复核记录。','evidence':[fact['id']]}
            result.update(status='succeeded',analysis={'mode':'llm_assisted','status':'succeeded','summary':'显式软件用例，仅验证引用持久化。','recommendations':[item],'risks':[item],'counterview':[item]})
            return result
        with patch('cecep_console.energy_agent.load_settings',return_value=ModelSettings()),patch('cecep_console.energy_agent.execute',side_effect=fixture_report):
            result=reassess(self.f.db,modified,{**self.f.body,'reason':'显式软件引用保存测试'},self.f.actor,'cited-risk-reassess',Access(principal=self.f.actor))
        updated=self.f.details(result['plan_id']);facts={f['id']:f for f in updated['evidence']}
        for section in ('recommendations','risks','counterview'):
            self.assertTrue(all(ref in facts for item in updated['analysis'][section] for ref in item['evidence']))
        self.assertEqual(facts[input_fact['id']]['text'],input_fact['text'])
        self.assertIn('研判输入',facts[input_fact['id']]['use'])
        self.assertTrue(any(w['rule']=='adopted_value_changed' for w in updated['analysis']['adopted_risk']['resolved']))
        self.assertFalse(any(w['rule']=='adopted_value_changed' for w in updated['analysis']['adopted_risk']['warnings']))

if __name__=='__main__':unittest.main()
