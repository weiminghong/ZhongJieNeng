"""Authenticated integration checks with synthetic contract evidence only."""
import io
import unittest
from docx import Document
from tests import test_energy_review_workbench as fixture
from cecep_console.energy_business_terms import contract_difference


class DeliveryTests(unittest.TestCase):
    tearDown=fixture.ReviewWorkbenchTests.tearDown
    get=fixture.ReviewWorkbenchTests.get
    post=fixture.ReviewWorkbenchTests.post

    def setUp(self):
        fixture.ReviewWorkbenchTests.setUp(self)
        self.pid=self.f.plan()
        self.path='/api/v1/energy/plans/'+self.pid
        p=self.get(self.path)
        self.point=p['points'][12]
        a,b=self.point['start'],self.point['end']
        mid=a.replace('12:00:00','12:30:00')
        self.record={'source_id':p['source_id'],'object_name':'隔离用例','kind':'contract','origin':'research',
            'start':a,'end':b,'available_at':'2024-12-31T01:00:00Z','basis':'合成合同非交易原件',
            'values':{'currency':'USD','quantity':3},'contract_details':{'number':'附一','name':'测试原件','counterparty':'购方','price_mode':'fixed'},
            'annex':{'mode':'physical','buyer':'购方','seller':'测试电站','grid':'测试电网','account':'户号甲','trading_unit':'计价单元',
                     'meter':'计量一','node':'节点甲','clause':'试验条款','confirmation':'试验确认单','bid_cap':30,'bid_floor':-5,
                     'curve':[dict(start=a,end=mid,quantity=1,price=-10),dict(start=mid,end=b,quantity=2,price=20)]}}
        self.rows=[dict(start=a,quantity=7,price=9,entitled_quantity=10,reason='显式测试报量')]

    def create(self,mode='physical'):
        self.record['annex']['mode']=mode
        cid=self.post('/api/v1/energy/business-records',self.record)['id']
        return dict(contract_id=cid,expected_revision=0,rows=self.rows,object_name='隔离用例',
                    average_power_assumption=True,quote_currency='USD',reason='按原件自动分时')

    def test_native_curve_conservation_and_prevent_overcommit(self):
        self.post('/api/v1/energy/business-records',{**self.record,'values':{'currency':'USD','quantity':4}},expected=409)
        b=self.create()
        for k,v in [('quantity',8),('price',31),('contract_quantity',0)]:
            self.post(self.path+'/business',{**b,'rows':[{**self.rows[0],k:v}]},expected=409)
        self.post(self.path+'/business',b)
        s=self.get(self.path+'/business')
        self.assertEqual(s['trade_limits'][0]['cap'],7)
        d=s['draft'];r=d['body']['rows'][0]
        self.assertEqual(r['contract_quantity'],3)
        self.assertEqual(contract_difference(d,dict(r,delivery_end=self.point['end']),5,12)['amount'],-6)
        self.post(self.path+'/business/quotation',{'business_draft_id':d['id'],'reason':'超过上限试验','curves':[
            dict(start=r['start'],segments=[{'quantity':7,'price':31}])]},expected=409)

    def test_financial_does_not_subtract_or_rewrite_prices_and_export_is_versioned(self):
        b=self.create('financial')
        self.post(self.path+'/business',b)
        s=self.get(self.path+'/business');d=s['draft']
        self.assertEqual(s['trade_limits'][0]['cap'],10)
        self.assertEqual(contract_difference(d,dict(d['body']['rows'][0],delivery_end=self.point['end']),5,12)['amount'],15)
        args=dict(revision=d['revision'],checks=0,archived=False)
        response=self.client.get(self.path+'/document',params=args)
        self.assertEqual(response.status_code,200)
        self.assertIn('application/vnd.openxmlformats',response.headers['Content-Type'])
        doc=Document(io.BytesIO(response.content))
        self.assertIn('测试原件',''.join(x.text for x in doc.paragraphs))
        self.assertEqual(self.client.get(self.path+'/document',params=dict(args,revision=0)).status_code,409)
        self.assertEqual(self.get(self.path)['points'][12],self.point)

    def test_no_receivable_or_certificate_without_review(self):
        self.post(self.path+'/business',self.create())
        self.post(self.path+'/business/performance',dict(expected_revision=0,review_id='fake',
            payment_reference='虚构',due_at='2025-02-01T00:00:00Z',paid_at=None,paid=0,
            recovery=0,penalty=0,adjustment=0,currency='USD',basis='测试凭证',reason='测试范围',
            confirmed=True,charges_separate=True,green=None),expected=409)

    def test_reviewer_cannot_claim_carry_or_receipt_without_evidence(self):
        from cecep_console.energy_report_judgement import validate
        item={'settlement_check':{'balanced':False,'carry':0}}
        for claim in ('尚有结转','账款已结清'):
            with self.assertRaises(ValueError):validate(item,{'conclusion':claim})
        validate(item,{'conclusion':'存在未结差额，绿证无结转'})
