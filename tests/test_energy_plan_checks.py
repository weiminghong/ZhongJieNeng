"""Authenticated, synthetic human-check contracts; never production approvals."""
import json
import os
import unittest
from unittest.mock import patch

from tests import test_energy_end_to_end_contract as authenticated
from cecep_console.energy_store import opened


def software_report(*args, **kwargs):
    return {'mode': 'llm_assisted', 'status': 'succeeded',
        'summary': '显式软件夹具：仅验证方案条目审核，不代表大模型执行。',
        'recommendations': [
            {'title': '核对日内出力与日前基线', 'text': '核对出力修订对应的偏差敞口，再确定采用范围。', 'evidence': ['scope']},
            {'title': '保留基线并跟踪新增资料', 'text': '资料尚不充分时保留基线，补齐依据后再判断。', 'evidence': ['model']}],
        'risks': [{'title': '核算依据待补', 'text': '权益、费用及结算资料缺失，不能认定正式收益。', 'evidence': ['money']}],
        'counterview': [{'title': '量价同点关系不足以直接申报', 'text': '同点高低关系仍需结合可用资料及适用约束核对。', 'evidence': ['scope']}]}


class PlanItemChecksTests(unittest.TestCase):
    setUp = authenticated.AuthenticatedWorkflowTests.setUp
    tearDown = authenticated.AuthenticatedWorkflowTests.tearDown
    get = authenticated.AuthenticatedWorkflowTests.get
    post = authenticated.AuthenticatedWorkflowTests.post

    def selected(self):
        with patch('cecep_console.energy_workflow.analyze', side_effect=software_report):
            pid = self.f.plan()
        p = self.get('/api/v1/energy/plans/' + pid)
        return p, '/api/v1/energy/plans/' + pid, {k: self.f.body[k] for k in ('source_id', 'day', 'cutoff', 'mode')}

    def check(self, root, scope, item, *, state='verified', note='', key=None, expected=200):
        report = self.get(root + '/checks')
        return self.post(root + '/checks', {**scope, 'digest': report['digest'],
            'review_revision': next(i['review_revision'] for i in report['items'] if i['key']==item),
            'item_key': item, 'state': state, 'reason': note, 'confirmed': True}, key=key, expected=expected)

    def test_every_item_gates_archive_and_archive_is_readonly(self):
        p, root, scope = self.selected()
        before = self.get(root + '/checks')
        self.assertEqual(before['total'], 4)
        self.assertFalse(before['all_passed'])
        archive = {**scope, 'confirmed': True, 'reason': '显式隔离整版审核'}
        self.post(root + '/archive', archive, expected=409)
        for item in before['items']:
            self.check(root, scope, item['key'])
        self.assertTrue(self.get(root + '/checks')['all_passed'])
        token = self.get(root + '/checks')['review_token']
        self.check(root, scope, before['items'][0]['key'], note='重新核对过的意见')
        self.post(root + '/archive', {**archive, 'review_token':token}, expected=409)
        self.post(root + '/archive', {**archive, 'review_token':self.get(root + '/checks')['review_token']})
        self.check(root, scope, before['items'][0]['key'], expected=409)
        self.assertEqual(self.get(root)['points'], p['points'])

    def test_failed_llm_cannot_bypass_item_checks_via_archive_api(self):
        failed={'mode':'llm_assisted','status':'provider_failed','summary':'显式失败夹具，验证归档守卫','recommendations':[],'risks':[],'counterview':[]}
        with patch('cecep_console.energy_workflow.analyze',return_value=failed):pid=self.f.plan()
        root='/api/v1/energy/plans/'+pid;scope={k:self.f.body[k] for k in ('source_id','day','cutoff','mode')}
        before=self.get(root);self.assertTrue(before['points'])
        self.assertFalse(self.get(root+'/checks')['ready'])
        response=self.post(root+'/archive',{**scope,'confirmed':True,'reason':'不能将失败输出当作已完成方案'},expected=409)
        self.assertIn('研判尚未完成',response['error']);self.assertIsNone(self.get(root)['archive'])

    def test_pending_check_cannot_overwrite_another_decision(self):
        _, root, scope = self.selected()
        report = self.get(root + '/checks')
        first, second = report['items'][:2]
        body = {**scope, 'digest':report['digest'], 'item_key':first['key'], 'review_revision':0,
                'confirmed':True, 'state':'verified'}
        self.check(root,scope,first['key'],state='rejected',note='核实偏差')
        self.post(root + '/checks',body,expected=409)
        self.post(root + '/checks',{**body,'item_key':second['key']})
        self.assertEqual(self.get(root+'/checks')['items'][0]['review']['state'],'rejected')

    def test_overlapping_adoption_needs_matching_confirmation(self):
        from cecep_console.energy_adoption_scope import incumbents, preview, require
        from cecep_console.energy_store import action
        p,_,_=self.selected()
        p['simulation']={'id':'isolated','current_business_time':p['points'][0]['start']}
        p['purpose']='day_ahead'
        old=preview(p,None,'day_ahead')
        start=old['starts'][0]
        with opened(self.f.db,write=True) as c:
            def confirm():
                action(c,self.f.actor,'simulation_adoption_confirmed_v1',p['id'],
                       {'session_id':'isolated','plan_id':p['id'],'starts':[start]})
            confirm()
            existing=incumbents(c,p)
            current=preview(p,None,'day_ahead',existing)
            self.assertEqual([x['start'] for x in current['replacements']],[start])
            body={'adoption_scope_hash':current['scope_hash']}
            with self.assertRaisesRegex(ValueError,'确认替换'):
                require(p,None,body,connection=c)
            body['replacement_confirmed']=True
            require(p,None,body,connection=c)
            confirm()
            with self.assertRaisesRegex(ValueError,'确认替换'):
                require(p,None,body,connection=c)

    def test_past_risk_may_be_read_but_never_approved(self):
        p, root, scope = self.selected()
        with opened(self.f.db,write=True) as c:
            row=dict(c.execute('SELECT * FROM energy_plan WHERE id=?',(p['id'],)).fetchone())
            facts=json.loads(row['evidence_json'])
            facts.append(dict(id='outside',kind='adopted_risk',name='前日风险',start='2000-01-01T00:00:00+00:00'))
            analysis=json.loads(row['analysis_json'])
            analysis['recommendations'][0]['evidence'].append('outside')
            row.update(id=p['id']+'-test',parent_id=p['id'],version=p['version']+1,analysis_json=json.dumps(analysis),evidence_json=json.dumps(facts))
            c.execute('INSERT INTO energy_plan VALUES('+','.join('?' for _ in row)+')',tuple(row.values()))
        root+='-test'
        item=self.get(root+'/checks')['items'][0]
        self.assertTrue(item['outside_scope'])
        self.assertTrue(item['evidence'][-1]['background_only'])
        self.check(root,scope,item['key'],expected=409)
        self.check(root,scope,item['key'],state='needs_review',note='按本版重算')

    def test_server_identity_retry_and_no_client_actor(self):
        _, root, scope = self.selected(); report = self.get(root + '/checks')
        body = {**scope, 'digest': report['digest'], 'item_key': report['items'][0]['key'], 'state': 'verified', 'reason': '', 'confirmed': True}
        first = self.post(root + '/checks', body, key='same-check-retry')
        self.assertEqual(first, self.post(root + '/checks', body, key='same-check-retry'))
        after = self.get(root + '/checks')
        self.assertEqual(after['history_total'], 1)
        self.assertEqual(after['history'][0]['actor_name'], '隔离主流程验收')
        self.assertTrue(after['history'][0]['at'])
        self.post(root + '/checks', {**body, 'actor_name': '伪造审核人'}, expected=409)
        self.post(root + '/checks', {**body, 'reason': '更换内容'}, key='same-check-retry', expected=409)

    def test_wrong_scope_digest_item_and_incomplete_negative_reason(self):
        _, root, scope = self.selected(); report = self.get(root + '/checks')
        body = {**scope, 'digest': report['digest'], 'item_key': report['items'][0]['key'], 'state': 'verified', 'reason': '', 'confirmed': True}
        for change in ({'day': '2025-01-02'}, {'digest': 'stale'}, {'item_key': 'absent'}, {'confirmed': False}, {'state': 'needs_review', 'reason': '短'}):
            self.post(root + '/checks', {**body, **change}, expected=409)
        self.assertEqual(self.get(root + '/checks')['history_total'], 0)

    def test_new_version_never_reuses_prior_checks_or_original_values(self):
        p, root, scope = self.selected(); before = self.get(root + '/checks')
        self.check(root, scope, before['items'][0]['key'])
        revised = self.post(root + '/revise', {**scope, 'reason': '隔离用例另存参考', 'changes': [{'start': p['points'][2]['start'], 'pv': 0}]})
        newroot = '/api/v1/energy/plans/' + revised['plan_id']
        fresh = self.get(newroot + '/checks')
        self.assertNotEqual(fresh['digest'], before['digest'])
        self.assertEqual(fresh['passed'], 0)
        self.assertEqual(fresh['history_total'], 0)
        self.assertFalse(fresh['ready'])
        self.check(root, scope, before['items'][1]['key'], expected=409)
        self.check(newroot, scope, fresh['items'][0]['key'], expected=409)
        self.assertEqual(self.get(root + '/checks')['history_total'], 1)
        self.assertEqual(self.get(root)['points'], p['points'])
        self.assertEqual(self.get(newroot)['points'][2]['model_pv'], p['points'][2]['model_pv'])

    def test_reader_and_other_source_scope_cannot_approve(self):
        _, root, scope = self.selected(); report = self.get(root + '/checks')
        body = {**scope, 'digest': report['digest'], 'item_key': report['items'][0]['key'], 'state': 'verified', 'confirmed': True}
        self.client.headers['x-knowledge-token'] = 'explicit-check-policy'
        def policy(source, roles):
            return patch.dict(os.environ, {'CECEP_KNOWLEDGE_ACCESS_JSON': json.dumps({'explicit-check-policy': {
                'principal': 'isolated:policy', 'roles': roles, 'scopes': [source], 'visibilities': ['public', 'internal'], 'environments': ['research', 'synthetic']}})})
        with policy(self.f.sid, ['reader']):
            self.get(root + '/checks')
            self.post(root + '/checks', body, expected=403)
        with policy('another-source', ['reader', 'editor']):
            self.assertEqual(self.client.get(root + '/checks').status_code, 403)
            self.post(root + '/checks', body, expected=403)

    def test_rejected_latest_conclusion_blocks_adoption_and_history_pages(self):
        _, root, scope = self.selected(); items = self.get(root + '/checks')['items']
        for item in items:self.check(root, scope, item['key'])
        self.check(root, scope, items[0]['key'], state='needs_review', note='待补新的资料')
        self.check(root, scope, items[0]['key'], state='rejected', note='依据仍未核实')
        report = self.get(root + '/checks')
        self.assertFalse(report['all_passed'])
        self.assertEqual(report['passed'], 3)
        self.assertEqual(report['items'][0]['review']['state'], 'rejected')
        self.assertEqual(len(report['history']), 5)
        self.assertEqual(len(self.get(root + '/checks?page=1')['history']), 1)
        self.post(root + '/archive', {**scope, 'confirmed': True, 'reason': '仍有不通过条目'}, expected=409)


if __name__ == '__main__':unittest.main()
