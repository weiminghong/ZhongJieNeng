"""Business Word exports from the selected immutable plan and review evidence."""
from io import BytesIO
from urllib.parse import quote
import re

from docx import Document
from docx.shared import Mm, Pt, RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from fastapi.responses import Response

from .energy_delivery_contract import MODES
from .energy_store import digest

INK='153147'
GREEN='096659'
MUTED='475F70'


def text(value):
    if value is None or value=='':return '待核'
    if type(value) in (int,float):return f'{value:,.2f}'
    msg=re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '',str(value))
    return re.sub(r'\b(?:[a-z][a-z_]*_)?[a-fA-F0-9]{24,}\b|\b[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\b','关联原件',msg)


def stamp(s):
    return s[:16].replace('T',' ') if s else '待核'


def money(currency):
    return {'USD':'美元','CNY':'人民币'}.get(currency,'币种待核')


def actor_name(key):
    if key and key.startswith('local:'):
        from .storage import Store
        with Store(readonly=True) as store:
            row=store.db.execute('SELECT display_name FROM auth_account WHERE user_id=?',(key[6:],)).fetchone()
            if row and row['display_name']:return row['display_name']
    return '姓名待核'


def element(tag,**kw):
    obj=OxmlElement('w:'+tag)
    for k,v in kw.items():obj.set(qn('w:'+k),str(v))
    return obj


def write(p,value,size=11,color=INK,bold=False):
    r=p.add_run(text(value))
    r.font.name='Times New Roman'
    r._element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'),'微软雅黑')
    r.font.size=Pt(size)
    r.font.color.rgb=RGBColor.from_string(color)
    r.bold=bold
    p.paragraph_format.space_after=Pt(3)
    p.paragraph_format.line_spacing=1.16


class Office:
    def __init__(self,title,subtitle,status):
        self.doc=Document()
        self.doc.core_properties.title=title
        self.doc.core_properties.author='光伏交易工作台'
        sec=self.doc.sections[0]
        sec.page_width,sec.page_height=Mm(210),Mm(297)
        sec.left_margin=sec.right_margin=Mm(18)
        sec.top_margin=sec.bottom_margin=Mm(20)
        sec.header_distance=sec.footer_distance=Mm(9)
        write(sec.header.paragraphs[0],f'光伏电力交易辅助决策     /     {status}',10,GREEN,True)
        footer=sec.footer.paragraphs[0]
        write(footer,'内部研究记录    ·    时间均为 UTC    ·    不作市场申报或结算凭证                         ',9,MUTED)
        footer._p.append(element('fldSimple',instr='PAGE'))
        write(footer,' / ',9,MUTED)
        footer._p.append(element('fldSimple',instr='NUMPAGES'))
        write(self.doc.add_paragraph(),title,20,INK,True)
        self.note(subtitle)

    def heading(self,value,new=False):
        p=self.doc.add_paragraph()
        p.paragraph_format.keep_with_next=True
        p.paragraph_format.page_break_before=new
        p.paragraph_format.space_before=Pt(9)
        write(p,value,14,GREEN,True)

    def note(self,value):
        write(self.doc.add_paragraph(),value,10,MUTED)

    def body(self,value):
        write(self.doc.add_paragraph(),value)

    def table(self,heads,rows,widths):
        if not rows:return
        t=self.doc.add_table(rows=0,cols=len(heads))
        t.autofit=False
        for col,w in zip(t.columns,widths):col.width=Mm(w)
        b=element('tblBorders')
        for edge in ('top','bottom','left','right','insideH','insideV'):
            b.append(element(edge,val='single',sz='4',color='CADBD7'))
        t._tbl.tblPr.append(b)
        for i,values in enumerate([heads,*rows]):
            row=t.add_row()
            pr=row._tr.get_or_add_trPr()
            if not i:pr.append(element('tblHeader'))
            if max(len(text(v)) for v in values)<120:pr.append(element('cantSplit'))
            for j,(cell,w,value) in enumerate(zip(row.cells,widths,values)):
                cell.width=Mm(w)
                cell._tc.get_or_add_tcPr().append(element('shd',fill=GREEN if not i else 'EBF4F1' if j==0 else 'FFFFFF'))
                para=cell.paragraphs[0]
                para.paragraph_format.space_before=Pt(3)
                if i and type(value) in (int,float):para.alignment=2
                write(para,value,10 if len(widths)<6 else 9,'FFFFFF' if not i else INK,not i or not j)

    def file(self,name):
        b=BytesIO()
        self.doc.save(b)
        return Response(b.getvalue(),media_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                        headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(name+'.docx'),
                                 'Cache-Control':'private, no-store'})


def plan_file(c,pid,revision,checks,archived):
    from .energy_plan_checks import snapshot
    from .energy_plan_business import current
    from .energy_joint_views import interval
    from .energy_joint_contract import READABLE_PROTOCOLS
    import json
    p,a,history=snapshot(c,pid)
    state=current(c,pid)
    draft=state['draft']
    if revision!=(draft or {}).get('revision',0) or checks!=len(history) or archived!=bool(p['archive']):
        raise ValueError('方案、业务资料或校验版本已变化，请核对当前记录后导出')
    data=(draft or {}).get('body',{})
    stage='日前' if p['purpose']=='day_ahead' else '日内'
    status='内部已采用' if archived else '草案待审核'
    suffix=' · 研究资料' if p['mode']=='reconstruction' else ''
    doc=Office('光伏发电与交易量价方案',f"{p['day']}   /   {stage}第 {p['version']} 版   /   信息截止 {stamp(p['cutoff_at'])}   /   业务版 {revision or '未登记'}",status+suffix)
    doc.heading('一、方案判断与审核范围')
    valid=a['ready'] and (not draft or state['analysis_current'] or archived)
    doc.body(p['analysis'].get('summary') if valid else '本版未完成有效研判，以下仅列保存事实及待核事项。')
    doc.note(f"保存时间 {stamp(p['created_at'])}    编制 {actor_name(p.get('actor'))}    逐条核验 {a['passed']} / {a['total']}")
    scope=state['scope']
    doc.table(['范围','区间数','计划电量（MWh）'],[[scope[k]['name'],str(scope[k]['count']),scope[k]['quantity'] if scope[k]['count'] else '—'] for k in ('draft','revised','confirmed')],[78,32,64])
    doc.heading('二、建议、条件与备选')
    if valid:
        for item in a['items']:
            v=item.get('details') or {}
            doc.body(item['title']+'　'+item['text'])
            doc.doc.paragraphs[-1].paragraph_format.keep_with_next=True
            doc.note('动作　'+text(v.get('action'))+'　适用条件　'+text(v.get('condition'))+'　备选　'+text(v.get('alternative')))
            doc.doc.paragraphs[-1].paragraph_format.keep_with_next=True
            review=item['review'] or {}
            doc.note('依据　'+('、'.join(f['name'] for f in item['evidence']) or '待补')+'　'+review.get('state_name','待核验')+'　'+review.get('actor_name','')+' '+(review.get('reason') or '')+' '+(stamp(review['at']) if review.get('at') else ''))
    else:doc.note('待按当前业务资料重新研判。')
    doc.heading('三、合同覆盖与报量边界')
    doc.body('交易对象　'+text(data.get('object_name')))
    for x in data.get('contracts',[]):
        r=x['record'];detail=r.get('contract_details',{});terms=r.get('annex',{})
        doc.body(text(detail.get('name'))+'　'+text(detail.get('number'))+f"　原件第 {r['version']} 版　"+x['check']['name'])
        doc.note('交付　'+MODES.get(terms.get('mode'),'交付方式待核')+'　'+stamp(r['start'])+' 至 '+stamp(r['end'])+'　原件依据　'+text(r['basis']))
        doc.note('登记合同总量 '+text(r['values'].get('quantity'))+' '+detail.get('quantity_unit','MWh')+'　合同价 '+text(r['values'].get('price'))+' '+money(r['values'].get('currency'))+'/'+detail.get('price_unit','MWh'))
        if terms:
            doc.note('购售双方　'+terms['buyer']+' / '+terms['seller']+'　交割点　'+terms['node']+'　条款　'+terms['clause'])
            doc.note('输配电方　'+terms['grid']+'　交易单元　'+terms['trading_unit']+'　计量点　'+terms['meter']+'　确认单　'+terms['confirmation'])
            doc.note('合同总量　'+text(r['values'].get('quantity'))+' '+detail.get('quantity_unit','MWh')+'　报价下限　'+text(terms.get('bid_floor'))+'　报价上限　'+text(terms.get('bid_cap'))+' '+money(data.get('quote_currency'))+'/MWh')
        doc.note('付款　'+text(detail.get('payment_terms'))+'　偏差责任　'+text(detail.get('deviation_terms')))
    if not data.get('contracts'):doc.note('本版未关联合同，覆盖量和权益待核。')
    for v in state['risks']:doc.note(v)
    if p['archive']:
        doc.body('采用意见　'+p['archive']['reason']+'　'+actor_name(p['archive'].get('actor'))+'　'+stamp(p['archive']['created_at']))
    limits={z['start']:z for z in state['trade_limits']}
    doc.heading('分时合同与报价')
    doc.note('电量单位 MWh，报价为'+money(data.get('quote_currency'))+'/MWh。确认采用的时段按本版归档记录列示。')
    if not data.get('rows'):doc.note('未登记业务草案，不以预测填充报量报价。')
    doc.table(['小时','合同量','另计实物量','可报上限','计划报量','计划报价','采用'],
              [[r['start'][11:16],r.get('contract_quantity'),limits[r['start']]['reserved'] if limits[r['start']]['items'] else None,limits[r['start']]['cap'],r.get('quantity'),r.get('price'),'是' if r['start'] in scope['confirmed']['starts'] else '—'] for r in data.get('rows',[])],[17,24,31,29,27,28,18])
    for curve in data.get('quote_curves',[]):
        doc.note(curve['start'][11:16]+'　'+('旧曲线待重核　' if data.get('quote_curve_stale') else '')+'　'.join(text(t['quantity'])+' MWh × '+text(t['price']) for t in curve['segments']))
    from .energy_business_profiles import components,SCHEMAS,COMMON
    for profile in components(data).values():
        doc.heading(profile['name'])
        labels={k:n for k,n,_ in COMMON+SCHEMAS[profile['kind']][1]}
        doc.table(['字段','保存内容'],[[labels[k],v] for k,v in profile['values'].items() if not isinstance(v,list)],[49,125])
        periods=profile['values'].get('capacity_periods',[])
        doc.table(['UTC小时','可用容量（MW）','调度上限（MW）','依据'],[[x['start'][11:16],x['available_capacity'],x['dispatch_limit'],x['basis']] for x in periods],[24,37,37,76])
        green=profile['values'].get('green_rows',[])
        doc.table(['UTC小时','属性量（MWh）'],[[x['start'][11:16],x['quantity']] for x in green],[54,120])
    calc=state.get('expected_calculation')
    if calc:
        doc.heading('经营核算假设与金额')
        doc.note(calc['formula'])
        doc.table(['费用项目','费率或金额','归属','税额'],[[x['name'],text(x['rate'])+' '+money(x['currency']),{'deduct':'另扣','included':'已含','information':'只列示'}.get(x.get('inclusion','deduct'),'待核'),{'tax_included':'已含税','tax_excluded':'未税另计','no_tax':'不涉及'}.get(x.get('tax_mode'),'未登记')] for x in calc['parameters'].get('fee_items') or []],[50,45,31,48])
        rounded=calc.get('rounded_amounts')
        totals=rounded['totals'] if rounded else calc['totals']
        doc.table(['研究毛额','明确费用','扣费参考'],[[totals['gross'],totals['cost'],totals['net_reference']]],[58,58,58])
        if rounded:
            spec=rounded['policy']
            doc.note('舍入 '+{'row':'逐时','day':'UTC日','period':'整期'}[spec['scope']]+'；'+str(spec['decimals'])+'位小数；'+('四舍五入' if spec['mode']=='half_up' else '五成双')+'；'+spec['basis'])
    doc.heading('附件　分时预测与申报依据',len(p['points'])>10)
    doc.note('功率用 MW，电量用 MWh。模型价为美元/MWh，价差按实时减日前保存。计划报价币种为'+money(data.get('quote_currency'))+'。')
    points=p['points']
    run=c.execute('SELECT * FROM energy_run WHERE id=?',(p['runs'].get('price_update'),)).fetchone()
    native=run and json.loads(run['input_json']).get('joint_protocol') in READABLE_PROTOCOLS
    forecasts=[]
    for x in points:
        band=interval(c,run,x['start'],'correction') if native and x.get('spread') is not None else {}
        forecasts.append([x['start'][11:16],x['model_pv'],x['pv'],x['baseline_price'],x.get('spread'),x.get('pre_declaration_price_reference') if stage=='日前' else x['price'] if x.get('updated_price') is not None else '未修订',
                          (text(band['q10'])+' 至 '+text(band['q90'])) if band.get('available') else '未提供'])
    doc.table(['小时','模型出力','采用参考','日前价','价差','实时参考','价差分位区间'],forecasts,[17,24,24,21,20,24,44])
    return doc.file(f"{p['day']}-{stage}量价方案-第{p['version']}版-业务{revision}版")


def report_file(c,rid,workspace_hash,archived,full=False,*,access=None):
    from .energy_period_report import detail,report_evidence
    from .energy_report_instances import workspace,SECTIONS,FIELDS
    from .energy_performance import contributions
    r=detail(c,rid)
    ev=report_evidence(c,r)
    if ev['status']!='verified':raise ValueError('本报告的固定依据无法核验')
    review=workspace(c,r)
    if workspace_hash!=review['hash'] or archived!=bool(r['archive']):
        raise ValueError('审核记录或归档状态已改变，请核对后再导出')
    b=r['body'];period={'day':'日报','week':'周报','month':'月报'}[r['period']]
    status='已归档' if archived else '待审核'
    doc=Office('光伏交易执行与复盘总结',f"{period}   /   {r['period_start'][:10]} 起   /   观察截止 {stamp(r['observed_until'])}   /   第 {r['revision']} 版",status+' · 研究核对')
    doc.heading('本期结果')
    if b['analysis']['status']=='provider_failed':doc.note('本版文字生成未完成，仅供核对固定记录。')
    else:
        statements=(b.get('summary') or '').replace('。；','。').split('。')
        doc.body('。'.join(statements[:2])+('。' if len(statements)>1 else ''))
    doc.note(f"已配对 {b['covered_hours']} / {b['expected_hours']} 小时　逐条通过 {review['approved']} / {review['total']}　生成 {stamp(r['created_at'])}")
    if archived:
        ar=r['archive']
        doc.body('归档意见　'+ar['opinion']+'　'+actor_name(ar.get('actor'))+'　'+stamp(ar['confirmed_at']))
    doc.heading('执行与合同核对')
    doc.note('电量单位 MWh，账单与收付保留原币种。')
    active=[item for item in b.get('business_plans',[]) if item.get('adopted_starts')]
    from .energy_trade_api import summaries
    groups=summaries(c,rid,access) if access is not None else []
    if not active and not groups:doc.note('本期无可见的关联采用记录，经营金额未核算。')
    for index,group in enumerate(groups,1):
        doc.body(f"隔离演练第 {index} 组记录　采用 {group['hours']} 小时　实物安排 {group['volume']} MWh　"
                 f"已交付 {group['delivered']} MWh　未销项 {group['issues']} 笔")
        if group.get('cash'):
            cash=group['cash']
            doc.body(f"现货成交 {cash['traded']} MWh　实交 {cash['spot']} MWh　"
                     f"有效账单 {cash['amount']/100:.2f} 美元　待收 {cash['receivable']/100:.2f} 美元　"
                     f"待付 {cash['payable']/100:.2f} 美元")
        if full and group['hourly']:
            doc.table(['交付 UTC','实物安排','实物交付','差价合同','绿电权益'],
                      [[x[k] for k in ('start','physical','fulfilled','financial','green')]
                       for x in group['hourly']],[48,30,30,30,30])
        doc.note('演练数量来自本报告截止时的分组记录，未计入正式经营金额。')
    for item in active:
        rec=item.get('reconciliation') or {}
        state='须重核' if item.get('reconciliation_stale') else '已复核销项' if rec.get('status')=='closed' else '待核对'
        doc.body(f"方案第 {item['plan_version']} 版　{len(item['adopted_starts'])} 个采用时段　{state}")
        doc.table(['小时','计划量','申报量','出清量','计量量','原账单金额'],
          [[stamp(q['start']),q.get('planned_quantity'),q.get('submitted_quantity'),q.get('day_ahead_cleared_quantity'),q.get('metered_quantity'),text(q.get('original_bill_amount'))+' '+money(q.get('bill_currency'))] for q in item.get('comparisons',[])],[36,24,24,24,24,42])
        parts=contributions(item)
        doc.table(['合同','原件版次','分解量（MWh）','差额'],[[x['name'],str(x['version']),x['quantity'],text(x['difference'])+' '+money(x['currency'])] for x in parts],[59,26,39,50])
        for calc in item.get('calculations',[]):
            if calc['phase']!='execution' or calc['id']!=rec.get('calculation_id') or item.get('reconciliation_stale'):continue
            doc.note('执行量单位 MWh，分项金额单位为'+money(calc['currency'])+'。')
            doc.table(['时段','日前收入','实时差量','合约调整','环境属性','费用','研究净额'],
                      [[stamp(q['start'])]+[q['outputs'].get(k) for k in ('day_ahead','real_time_difference','contract_difference','green_attribute','cost','net_reference')] for q in calc['rows']],[35,24,24,24,23,17,27])
        cash=item.get('performance')
        if cash:
            doc.note('收付凭据　'+cash['payment_reference']+'　到期 '+stamp(cash['due_at'])+'　'+cash['basis'])
            doc.table(['回收','考核','补退','应收','实收','待结差额'],[[cash[k] for k in ('recovery','penalty','adjustment','receivable','paid','balance')]],[27,27,28,31,31,30])
            if cash['green']:
                g=cash['green']
                doc.note(f"核销 {g['count']} 张　结转 {text(g['carry_mwh'])} MWh　核销金额 {text(g['amount'])} 已替换属性估算 {text(cash['prior_attribute'])}")
        else:doc.note('本版尚未绑定收付与核销凭据。')
    states={'approved':'已通过','needs_info':'待补充','legacy_archived':'原版已归档'}
    if not full:
        doc.heading('分项目标与同点结论',True)
        for section,label in SECTIONS.items():
            entries=[x for x in review['items'] if x['section']==section]
            decisions=[x for x in entries if not x['id'].startswith('record-') or x['history'] or x['state']=='needs_info']
            if not entries:continue
            doc.heading(label)
            doc.table(['项目与审核','复盘结论','建议或后续验证'],[
                [x['title']+' · '+states.get(x['state'],'待审核'),x['fields'].get('conclusion'),
                 x['fields'].get('action') or x['fields'].get('verification')] for x in decisions],[45,66,63])
            if len(entries)>len(decisions):
                doc.note(f"另有 {len(entries)-len(decisions)} 条原件核对，逐笔量价见执行表，完整依据见审核明细。")
            for x in decisions:
                if x['history']:
                    h=x['history'][-1]
                    doc.note(x['title']+'　修订 '+stamp(h['at'])+'　'+h['operator_name']+'　'+h['reason'])
                if x.get('review') and x['state']=='needs_info':doc.note('待补　'+x['review']['reason'])
        scoring=(b.get('forecast_diagnostics') or {}).get('scoring') or {}
        if scoring.get('direction'):
            doc.heading('价差方向核对')
            doc.table(['时点','命中','有效时段','中性时段','准确率'],[
                [d['name'],str(d['matches']),str(d['count']),str(d['neutral']),text(d['accuracy']*100)+'%' if d.get('accuracy') is not None else '无样本'] for d in scoring['direction']],[46,30,33,33,32])
    for section,label in (SECTIONS.items() if full else []):
        entries=[x for x in review['items'] if x['section']==section]
        doc.heading(label)
        if not entries:doc.note('本版无该项记录。')
        for x in entries:
            title=doc.doc.add_paragraph()
            title.paragraph_format.keep_with_next=True
            title.paragraph_format.space_before=Pt(8)
            write(title,x['title']+'　'+{'approved':'已通过','needs_info':'待补充','legacy_archived':'原版已归档'}.get(x['state'],'待审核'),11,INK,True)
            doc.note('　'.join(y['label']+' '+y['text'] for y in x.get('facts',[])) or '依据见原版报告')
            doc.doc.paragraphs[-1].paragraph_format.keep_with_next=True
            doc.table(['内容','本版意见'],[[name,x['fields'][k]] for k,name in FIELDS.items() if x['fields'].get(k)],[30,144])
            for change in x.get('history',[]):
                doc.note('修订 '+stamp(change['at'])+'　'+change['operator_name']+'　'+change['reason'])
            if x.get('review'):
                doc.note('复核 '+stamp(x['review']['at'])+'　'+x['review']['operator_name']+'　'+x['review']['reason'])
    doc.heading('附件　已结束时段的预测与实绩',True)
    doc.note('价格和价差用美元/MWh，功率用 MW。价差为实时减日前。')
    doc.table(['小时','申报前价差','实际价差','日前功率','修正功率','原始实绩'],
              [[stamp(q['start']),q.get('predeclaration_spread'),q.get('spread_actual'),q.get('baseline_pv'),q.get('updated_pv'),q.get('raw_pv_actual')] for q in ev.get('forecasts') or [] if q['end']<=r['observed_until']],[40,30,26,26,26,26])
    return doc.file(f"{r['period_start'][:10]}-交易{period}-第{r['revision']}版"+('审核明细' if full else '总结'))
