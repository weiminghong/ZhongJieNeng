"""Evidence-bound observations for newly generated, tools-only period reports."""
from .energy_report_judgement import validate, validate_claims


def describe(body):
    paired=[]
    for item in body['instances']:
        facts={f['label']:f['text'] for f in item['facts']}
        key=item['id']
        j=item.get('judgement')
        section=item['section']
        first=item['facts'][0] if facts else None
        observation=first['label']+'为'+first['text'] if first else '该项缺少配对资料'
        conclusion=item.get('metric_statement') or observation
        conditions=facts.get('结论范围') or facts.get('适用范围') or facts.get('比较口径')
        cause='本期只有同点观测，尚无独立归因凭据'
        action,verification={
            'prediction':('核对误差较大时段的输入截止与实际揭示时间','下轮在同一组已揭示时段复算偏差'),
            'adoption':('按采用批次核对原方案和生效量','将同一时段的原方案、采用值分别与实际值比较'),
            'settlement':('逐笔匹配成交、交付和账单，分开核对资金','补正后生成新版，分别检查账单差额与未核销额'),
            'risk':('分开核实漏报与误报时段','用后一观察窗口检查同版阈值的命中和漏报'),
            'improvement':('保留原条件，在后续窗口做同点对照','记录入选和剔除时段，分别统计改善与退化'),
            'experience':('确认适用范围后再留存，引用时保留来源','下轮核对是否满足条件，撤回后检查新分析排除该经验'),
        }[section]
        if j:
            conclusion=f"{facts['共同样本']}中，{j['name']}。"
            if j['kind'] in ('improved','degraded'):
                change=facts['误差变化']
                conclusion=f"{item['title']}在 {facts['共同样本']}共同样本上的平均绝对误差变化为 {change}。"
                paired.append(conclusion)
                cause='以同一实际值对照，差额按后值减前值计算。具体驱动因素待核实'
                action='逐时检查修正方向与实际偏差相反的区间，保留修正前后两个版本'
            elif j['kind']=='zero_error':
                action='保留两组零误差记录，单独评价非零样本'
        elif '平均绝对误差' in facts:
            conclusion=f"{item['title']}配对 {facts['共同样本']}，平均绝对误差 {facts['平均绝对误差']}。"
        elif key=='feedback-power':
            conclusion=f"原模型与等权组合的平均绝对误差依次为 {facts['原模型 / 候选误差']}。{facts['候选状态']}。"
            cause=facts['同点复算']
            action='固定原模型和组合权重，对比下一批已揭示出力'
        elif key=='market-quality':
            conclusion=observation+'。价差核对结果为'+facts['价差与两价不符']
            cause=facts['资料时标']
            action='先对齐辐射归属小时，再剔除两价与价差冲突的记录'
        elif key.startswith('event-'):
            conclusion='。'.join(f['label']+'中，'+f['text'] for f in item['facts'] if '命中' in f['text']) or observation
            cause='事件按当时的阈值与已揭示实际配对，漏报原因待核实'
        elif key=='settlement-scope':
            conclusion='常规原件未提供可比账单。分组交易按授权单独核对。'
            cause='核算、收付和冲正各有独立凭据，不能用预测价格代替账单'
        elif key=='adoption-scope':
            conclusion='未取得整版归档对照，分组采用按各批次的生效时段核对。'
        elif key=='experience-scope':
            conclusion=f"已配对 {facts['配对范围']}，经验仍待人工确认。"
            cause='本期观察尚未经过后续独立窗口复核'
        elif key=='risk-scope':
            conclusion='本报告未记录风险触发，尚不能判定是否存在漏报。'
        fields=dict(conclusion=conclusion,cause=cause,action=action,
                    condition=conditions or f"限本报告截止前可核实的{item['title']}记录",
                    verification=verification)
        validate(item,fields)
        validate_claims(body,fields)
        item['fields']=fields
    body['analysis']['brief']='fixed_evidence_v1'
    body['summary']=(''.join(paired[:2]) or f"本期已配对 {body.get('covered_hours',0)} 小时。")
