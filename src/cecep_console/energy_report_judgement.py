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


def validate(item,fields):
    conclusion=fields.get('conclusion','')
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
