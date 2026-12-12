"""Provider-boundary validation for structured report generation."""
import io,json,unittest
from types import SimpleNamespace
from unittest.mock import patch
from cecep_console import energy_report_generation as generation
from cecep_console.energy_report_instances import candidates

class GenerationTests(unittest.TestCase):
    def setUp(self):
        self.items=candidates({'metrics':{},'covered_hours':0,'expected_hours':24})
        self.context={'scope':{'source_id':'synthetic-source'},'instances':self.items}
        self.settings=SimpleNamespace(ready=True,model='fixture-model',base_url='http://127.0.0.1:9999/v1',api_key='software-fixture-key',max_output_tokens=2048,timeout_seconds=1)
        self.parsed={'summary':'已形成分项复盘，缺项按原记录保留。','instances':[{'id':x['id'],'title':x['title'],'fields':{'conclusion':'已有事实可核对，缺项尚待补全。','cause':'当前原因证据不足，不能确定归因。','action':'补充对应资料后继续核验。','condition':'仅适用于本批已保存的资料。','verification':'按同一时段原始资料重新核验。'},'evidence':x['evidence']} for x in self.items]}
    def call(self,parsed):
        def response(request,**kwargs):
            sent=json.loads(json.loads(request.data)['messages'][1]['content']);ids={x['id'] for x in sent['instances']}
            current={**parsed,'instances':[x for x in parsed['instances'] if x['id'] in ids]}
            return io.BytesIO(json.dumps({'choices':[{'message':{'content':json.dumps(current,ensure_ascii=False)}}]}).encode())
        with patch.object(generation,'load_settings',return_value=self.settings),patch.object(generation,'provider_open',side_effect=response):return generation.analyze([],self.context)
    def test_complete_instances_keep_exact_facts_and_generated_fields(self):
        result=self.call(self.parsed);self.assertEqual(result['status'],'succeeded')
        self.assertEqual(len(result['instances']),6)
        for original,item in zip(self.items,result['instances']):self.assertEqual(item['facts'],original['facts']);self.assertTrue(all(item['fields'].values()))
    def test_partial_old_narrative_cannot_be_approved_as_five_complete_fields(self):
        for k in ('condition','verification'):
            partial=json.loads(json.dumps(self.parsed))
            partial['instances'][0]['fields'].pop(k)
            self.assertEqual(self.call(partial)['status'],'provider_failed')

    def test_missing_instance_foreign_reference_and_numeric_claim_fail_closed(self):
        invalid=json.loads(json.dumps(self.parsed));invalid['instances'].pop();self.assertEqual(self.call(invalid)['status'],'provider_failed')
        invalid=json.loads(json.dumps(self.parsed));invalid['instances'][0]['evidence']=['foreign-instance'];self.assertEqual(self.call(invalid)['status'],'provider_failed')
        invalid=json.loads(json.dumps(self.parsed));invalid['instances'][0]['fields']['conclusion']='已取得100元收益';result=self.call(invalid)
        self.assertEqual(result['status'],'provider_failed');self.assertFalse(any(x['fields']['conclusion'] for x in result['instances']))
    def test_unconfigured_provider_returns_facts_without_fabricated_narrative(self):
        with patch.object(generation,'load_settings',return_value=SimpleNamespace(ready=False)),patch.object(generation,'provider_open') as network:
            result=generation.analyze([],self.context);network.assert_not_called()
        self.assertEqual(result['mode'],'deterministic_tools_only');self.assertFalse(any(any(x['fields'].values()) for x in result['instances']))

if __name__=='__main__':unittest.main()
