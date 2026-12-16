"""Deterministic metric meaning constrains both generated and edited prose."""
import math,re


def assess(metric):
    count=metric.get('count',0);before=metric.get('before_mae');after=metric.get('after_mae')
    finite=lambda x:type(x) in (int,float) and math.isfinite(x)
    if not count or not finite(before) or not finite(after):kind='unpaired'
    elif before==0 and after==0:kind='zero_error'
    elif abs(after-before)<=1e-10:kind='unchanged'
    else:kind='improved' if after<before else 'degraded'
    names={'unpaired':'缺共同样本，不能评价改进','zero_error':'同样本误差均为零，没有进一步降低空间',
           'unchanged':'同样本误差持平，不能据此判定模型失效','improved':'仅当前共同样本误差降低','degraded':'仅当前共同样本误差增大'}
    minimum=metric.get('minimum_samples')
    insufficient=minimum is not None and count<minimum
    scope='未达本版最少样本数，仅列本批观测差异' if insufficient else '仅当前共同样本，不推断整体或未来效果'
    return {'kind':kind,'count':count,'before':before,'after':after,'small_sample':count<24 or insufficient,
            'minimum_met':not insufficient if minimum else None,'name':names[kind],'scope':scope}


def direction_statement(d):
    total, hit = d['count'], d['matches']
    if not total:return '本期仅有中性样本，方向不计分。'
    forecast = ('预测实时价均高于日前价' if d['positive']==total else
                '预测实时价均低于日前价' if d['negative']==total else '预测价差方向未集中于同一侧')
    opposite = total-hit-d['zero_count']
    if hit*2>total:decision='大多数时段预测与实际同向'
    elif opposite*2>total:decision='大多数时段预测与实际反向'
    else:decision='同向与反向均未过半'
    return forecast+'，'+decision+'。'


def weather_statement(groups):
    directions={('下降' if r['after']<r['before'] else '上升' if r['after']>r['before'] else '持平') for r in groups}
    if len(directions)==1:
        return '按相邻云量分组，本期有配对的目标平均绝对误差均'+next(iter(directions))+'。'
    return '按相邻云量分组，各目标的平均绝对误差变化不一致。'


def validate_claims(body,fields):
    """Reject explicit unsupported outcome assertions across all editable fields."""
    text='。'.join(fields.values())
    for clause in re.split(r'[，。；！？,;\n]|但是|但|然而|不过',text):
        clause=re.sub(r'\s+', '', clause)
        if not body.get('cause_verified') and re.search(
                r'(?:已证实|已核实|确定|确认|必然).{0,22}(?:导致|引起|归因于)|(?:根本原因|唯一原因|直接原因)(?:是|为|已确定)',clause
                ) and not re.search('未确认|未证实|无法|不能|不确定',clause):
            raise ValueError('缺少独立归因凭据，不能将相关现象写成确定原因')
        if re.search(r'无法|不能|尚未|未能|不代表|不等于|不应|不能认定|无法确定|不构成|不计算',clause):
            continue
        if body.get('formal_net') is None and re.search(
                r'(?:净收益|净利润|实际收益|正式净额|确定收益|实际获利)(?:已确认|确认为|为|达到|增加|提高|减少|[：:]|[+−-]?\s*\d)|'
                r'(?:已实现|已确认|确定获得|实际取得|确认实现).{0,12}(?:净收益|净利润|实际收益|盈利|收益)',clause):
            raise ValueError('本报告缺少正式净额依据，不能确认实际收益')
        if not body.get('manual_hours') and re.search(
                r'人工(?:修改|调整|干预|采用).{0,10}(?:提高|降低|改善|增收|获利|减少|有效)',clause):
            raise ValueError('缺少可对照的人工调整记录，不能认定人工效果')


def validate(item,fields):
    conclusion=fields.get('conclusion','')
    if item.get('id')=='market-weather':
        if '误差' not in conclusion and '偏差' not in conclusion:
            raise ValueError('云量分组核对的是平均绝对误差变化，请明确区分误差与出力、电价本身')
        if re.search(r'(?:功率|出力|价格|实时价|电价)(?:本身|均|都|大幅|显著|明显|出现|有所)*(?:下降|上升|降低|上涨)',conclusion):
            raise ValueError('本项不能据误差变化推断出力和价格的涨跌')
    cash=item.get('settlement_check')
    if cash:
        if cash['carry']==0 and re.search('有结转|存在结转|尚需结转|仍需结转|仍待结转|有余量',conclusion):
            raise ValueError('凭据结转为零，不得声称有结转')
        if cash['carry'] and re.search('无结转|没有结转|全部核销|无需结转',conclusion):
            raise ValueError('还有结转权益，不得声称已全部核销')
        if (not cash['balanced'] and re.search('已核平|已结清|已付清|无未结差额|没有差额',conclusion)) or (
                cash['balanced'] and re.search('存在未结|仍有差额|尚未结清',conclusion)):
            raise ValueError('收付判断与本版未结差额不符')
    if item.get('id','').startswith('direction-'):
        line=next((f.get('text','') for f in item.get('facts',[]) if f.get('label')=='方向命中'),'')
        pair=re.match(r'(\d+)\s*/\s*(\d+)',line)
        if pair:
            hit,total=map(int,pair.groups())
            if 2*hit>total and re.search('反向分布|普遍反向|多数[^，。]*反向|方向相反为主|反向为主|多数[^，。]*未命中',conclusion):
                raise ValueError('同向命中过半，不能写成以反向为主')
            if 2*hit<=total and re.search('同向分布|普遍同向|多数[^，。]*同向|同向为主|多数[^，。]*均命中',conclusion):
                raise ValueError('同向命中没有过半，不能写成以同向为主')
        claim=re.search(r'达标|达成目标|达到目标|未达(?:到)?(?:预期|目标|要求)|(?:通过|达到)验收',conclusion)
        if claim:raise ValueError('请删除“'+claim.group()+'”。方向命中未绑定验收阈值及企业对照，仅描述本批预测方向与实际的差异')
    if item.get('id')=='joint-coverage' and re.search(r'已达标|样本达标|通过验收|达到验收|完成联合校准',conclusion):
        raise ValueError('只能描述当前样本的经验覆盖与研究目标，不判定达标或校准')
    j=item.get('judgement')
    if not j:return
    text='；'.join(fields.values());kind=j['kind'];conclusion=fields.get('conclusion','')
    if kind=='zero_error':
        if not re.search(r'零误差|误差(?:均|已|都|已均)?为零|无误差|未出现误差|没有(?:进一步)?(?:降低|改善)空间',conclusion):raise ValueError('零误差样本须明确说明无进一步降低空间，不能称修正无效')
        if re.search(r'(?:修正|修订|模型|算法|预测)(?:无效|失效|失败|故障)',text):raise ValueError('零误差不能推断修正无效或模型故障')
    if kind in ('zero_error','unchanged','unpaired') and re.search(r'(?:显著|明显|大幅|有效)(?:降低|改善|提高|提升)|(?:误差|精度)(?:显著改善|明显提升)',text):raise ValueError('持平或缺样本不能声称误差改善')
    if kind=='improved' and re.search(r'误差(?:增大|上升|变大|恶化)',conclusion):raise ValueError('结论方向与固定指标不一致')
    if kind=='degraded' and re.search(r'误差(?:降低|下降|减小|改善)',conclusion):raise ValueError('结论方向与固定指标不一致')
    if j['small_sample'] and re.search(r'整体(?:有效|改善|提升)|普遍(?:有效|适用)|已验证(?:整体|稳定)|可以推广|长期有效',text):raise ValueError('少样本不能推广为整体或长期结论')
