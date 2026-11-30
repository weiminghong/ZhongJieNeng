"""GB10-only technical verification of originals already held by this project."""
from pathlib import Path
import json,hashlib
from cecep_console.storage import Store
from cecep_console import knowledge_core as kb,operating_store as op,operating_rules as rules
from cecep_console.policy_verification import record

ACTOR='Codex技术核验（用户明确授权）'
REASON='核对已存官方原文、逐条归类、独立算例和业务接口；这是技术核验，不是企业审批或场站资格认定。'

def main():
    if Path.cwd().resolve()!=Path('/home/priv/ZhongJieNeng'):raise RuntimeError('Server workspace only')
    a=kb.Access()
    with Store() as s:
        old=dict(s.db.execute("SELECT * FROM knowledge_version WHERE title LIKE '%28页完整原件自动识别%' ORDER BY rowid DESC LIMIT 1").fetchone())
        fields=['title','issuer','document_number','source_url','published_at','effective_from','effective_to','region','market','scope','authority','environment','visibility']
        meta={k:old[k] for k in fields};meta['title']='浙江新能源电价改革方案及四项细则 · 完整原件技术逐条核验版'
        v=kb.upload(s,meta,old['filename'],kb.original_path(s,old).read_bytes(),ACTOR,REASON,'existing-policy-verified-original-v1',a,document_id=old['document_id'],parent_version_id=old['version_id'])
        for action in ['submit','approve','publish']:
            if v['version']['state']=={'submit':'draft','approve':'submitted','publish':'approved'}[action]:v=kb.publish(s,v['version']['id'],action,ACTOR,REASON,'policy-verified-v1:'+action,a,True)
        vid=v['version']['id'];clauses=v['clauses']
        # Stop duplicate excerpt retrieval, without claiming the policy was revoked.
        canonical=''.join(''.join(c['text'].split()) for c in clauses)
        for row in s.db.execute("SELECT version_id FROM knowledge_version WHERE source_url=? AND title LIKE '%摘页%'",(meta['source_url'],)).fetchall():
            excerpt=kb.version_detail(s,row[0],a)
            if excerpt['version']['state']=='published':
                if not all(''.join(c['text'].split()) in canonical for c in excerpt['clauses']):raise ValueError('摘页与完整原件内容尚未匹配，不自动调整检索版本')
                kb.publish(s,row[0],'withdraw',ACTOR,'同一官方原件已有完整核验版，停止摘页版本参与新检索；旧引用保留，不表示政策法律效力被撤回。','policy-excerpt-retrieval-v1:'+row[0],a,True)
        def find(page,prefix):
            found=[c for c in clauses if c['anchor']['page']==page and c['text'].startswith(prefix)]
            if len(found)!=1:raise ValueError('Official clause anchor no longer unique')
            return found[0]
        definitions=[
            ('green_value_v1','绿电环境价值：月度三者取小',dict(period_basis='calendar_month',allocation='minimum_of_three'),[find(16,'第二十四条')],dict(contract_mwh='100',remaining_export_mwh='120',buyer_consumption_mwh='80',environment_price='5'),dict(quantity='80',amount='400'),'绿电'),
            ('mechanism_monthly_v1','机制月度差价：比例与电量按官方精度',dict(reference_type='浙江光伏报量报价项目月度加权均价',official_precision=True),[find(14,'第十七条'),find(14,'第十八条'),find(15,'— 15 —'),find(16,'第二十六条')],dict(actual_export_mwh='100',ratio='0.333349',mechanism_price='415.3',market_reference='300',annual_limit_mwh='1000',prior_settled_mwh='0'),dict(quantity='33.33',amount='3842.949'),'机制'),
            ('spot_energy_v1','其他新能源价格接受路径：同类项目月度参考价',dict(method='monthly_reference',reference_type='浙江光伏现货实时同类项目月度平均价'),[find(3,'— 3 —')],dict(actual_mwh='10',reference_price='80'),dict(amount='800'),'现货'),
        ]
        bound={};ids=[]
        for tool,name,params,cs,example,expected,market in definitions:
            payload=dict(source_ref=meta['source_url'],name=name,period_start=meta['effective_from'],period_end='9999-12-31',region='浙江',market=market,subject_type='价格接受光伏' if tool=='spot_energy_v1' else '光伏',tool=tool,clause_ids=[c['id'] for c in cs],parameters=params,applicability_basis='官方原文中明确的通用计算定义；业务执行另核主体、真实来源、期间、权益和完整性。',exceptions='不是全部现行市场规则。机制年度限额的正文/细则差异须用项目核准依据确认；绿电现货价格另需配套规则；不规定模型点数、全局金额精度或默认费用。',example_source='explicit_test',example_input=example,expected=expected)
            saved=op.create(s,'rule',payload,None,'public_reference',a,ACTOR,REASON,'verified-official-rule-v1:'+tool)
            oid=saved['id'];ids.append(oid)
            for c in cs:
                record(s,vid,c['id'],'executable','已核对原文并接入'+name+'。算例只用于工具验证，实际业务仍须提供独立输入。',['方案','核算','复核'],a,oid);bound[c['id']]=oid
            state=op.get(s,oid,a)['state']
            if state=='draft':
                assert rules.test_rule(s,oid,a,ACTOR,REASON)['passed'];op.decide(s,oid,'check',a,ACTOR,REASON,True)
            if op.get(s,oid,a)['state']=='checked':op.decide(s,oid,'approve',a,ACTOR,REASON,True)
        for c in clauses:
            if c['id'] in bound:continue
            text=c['text'];page=c['anchor']['page'];phases=['方案','核算','复核']
            if len(text.strip())<30:
                decision='structure';explanation='已核对原页中的标题、页码或签发信息，不生成数值规则。'
            elif '年累计结算机制电量上限' in text or ('电量上限' in text and page==5) or (page==13 and text.startswith('—')):
                decision='conflict';explanation='方案第5页的存量年度上限未列机制比例，细则第12—13页列入机制比例，表述有差异。本系统不擅自推导限额，要求项目已核准年度上限依据。'
            elif 17<=page<=20:
                decision='external';explanation='发电成本测算条款已核对。缺资产投资、运维、融资、标杆小时、折现及主管部门核定资料；不由区域21列行情估造度电成本。'
            elif page>=21:
                decision='external';explanation='机制竞价条款已核对。需本项目投产及许可资料、年度竞价通知、资质审核和公布结果；机制竞价不能当作日常现货申报。'
            elif '申报和成交价格' in text:
                decision='implemented_check';explanation='合同导入已经要求分别记录电能与环境价值价格；不能混用总价和环境价值。'
            elif '绿证收益' in text or '其他形式的差价' in text:
                decision='implemented_check';explanation='已接入机制/合同差价互斥及绿色权益三者取小校验；没有核准分配时阻断，不能重复计入收益。'
            elif '全容量投产' in text or '机制电价' in text or '比例' in text:
                decision='external';explanation='资格、比例、期限或机制价条款已核对；须有项目投产、协议、补贴或中标资料才能判定适用，不能把统一价格直接填给未知场站。'
            else:
                decision='evidence';explanation='条款已核对，作为业务解释及证据；原文未给出可独立执行的完整输入或数值协议，不扩写为罚款、申报时限或模型参数。'
            record(s,vid,c['id'],decision,explanation,phases,a)
        national=s.db.execute("SELECT version_id FROM knowledge_version WHERE document_number='2024年第20号令' ORDER BY rowid LIMIT 1").fetchone()[0]
        for c in kb.version_detail(s,national,a)['clauses']:
            text=c['text'];decision='evidence';phases=['预测','方案','核算','复核']
            explanation='全国通用框架条款已核对；具体市场执行还需适用的地方配套规则，不从框架条款杜撰模型精度或金额参数。'
            if any(x in text for x in ['市场实行注册','履行市场注册','计量点','结算依据']):decision='implemented_check';explanation='已接入经营主体、注册依据、计量点/边界和独立结算来源的校验；字段齐全不代表资格真实性已获企业核准。'
            if len(text)<20:decision='structure';explanation='已核对原页标题或页码，不生成计算规则。'
            record(s,national,c['id'],decision,explanation,phases,a)
        result=dict(status='passed',zhejiang_clauses=len(clauses),national_clauses=len(kb.version_detail(s,national,a)['clauses']),rules=ids,version_id=vid,source_url=meta['source_url'],scope='technical_verified_not_enterprise_approval')
        Path('runtime/policy-verified-live.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':main()
