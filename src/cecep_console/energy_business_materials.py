"""Development requirements are excluded from the business evidence boundary."""
from __future__ import annotations
import copy

POLICY='business_materials_only_v1'
NOTICE='此文字分析引用了不应参与业务的开发资料，已停用；请仅按业务数据重新分析。'
TITLES=('科技创新项目申请书','产学研项目申报书','中节能项目技术方案讲解')


def excluded(fact):
    return isinstance(fact,dict) and (fact.get('kind')=='project_document' or fact.get('role')=='project_requirement'
        or fact.get('technical_index_only') is True or any(t in str(fact.get('name','')) for t in TITLES))


def contains(facts):
    return any(excluded(f) for f in facts or [])


def business_facts(facts):
    return [f for f in facts or [] if not excluded(f)]


def require_business_facts(facts):
    if contains(facts):raise ValueError('开发项目书、申报书和演示材料不属于业务依据，不能用于当前操作')


def inactive_analysis(analysis):
    result=copy.deepcopy(analysis or {})
    result.update(status='excluded_material',material_excluded=True,manual_revision=False,summary=NOTICE,recommendations=[],risks=[],counterview=[])
    result.pop('retrieval',None)
    return result


def business_result(result):
    if not result or not contains(result.get('evidence')):return result
    value=copy.deepcopy(result);value.update(status='failed',analysis=inactive_analysis(value.get('analysis')),evidence=business_facts(value.get('evidence')))
    value['checks']=[NOTICE]
    return value
