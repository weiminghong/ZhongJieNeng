import type {UsageAssessment} from './businessTypes';
import {businessText} from './presentation';
export default function ResearchQualification({assessment}:{assessment?:UsageAssessment}){
 return <section className="research-qualification" aria-label="研究结果适用边界"><strong>{assessment?.name||'历史研究假设待重新确认'}</strong><p>{businessText(assessment?.notice||'此结果不具备正式经营适用资格；原始金额与参数保留，不能作为真实申报或官方结算。')}</p><p>假设依据：{businessText(assessment?.parameter_basis||'历史记录未提供逐次明确确认的假设来源；零费用不代表真实业务无费用。')}</p>{assessment?.missing?.length&&<p>正式业务还缺：{assessment.missing.join('、')}。</p>}</section>;
}
