"""Read-only factor evidence. Archived global analysis is never local attribution.

The pinned original script fits separate estimators. Even equal feature sets do
not prove estimator identity; this archive is deliberately independent research.
No analysis script is imported or executed here.
"""
import csv
import json
import math
from datetime import datetime, timedelta
from pathlib import Path

from .energy_imports import checked_file
from .energy_store import opened
from .energy_contracts import instant
from . import energy_model_services as services
from . import energy_views as views

BASE = 'source_project/energy_poc/'
OUTPUT = BASE + 'outputs_natural_202304_202601_final_significance_perm_shap/'
ASSETS = {
    'script': (BASE+'final_significance_analysis.py', '1d8ab747613570295cf04a9c2784ef3df92cbe7a96d33e00e66aead60b67ca54'),
    'summary': (OUTPUT+'final_significance_summary.json', '92c7fdec667aae7f69bb0a39492a9843a8e4e3473ad3a5271580c473f733bf05'),
    'ranking': (OUTPUT+'feature_significance_permutation_shap.csv', '435a9f625d8d1a47f945322350d5a385aab9b7aacfbe26ca8011d919229db8b8'),
}
MODULE = {'pv_day':'day_ahead_generation', 'pv_update':'intraday_generation_correction',
          'price_day':'day_ahead_price', 'price_update':'intraday_spread_enhanced944'}
METHODS = {
    'permutation': ('permutation_mae_increase', 'rank_permutation', '置换后平均绝对误差增加', '打乱单个输入后，测试集平均绝对误差的变化；允许负值，不表示因果影响。'),
    'shap': ('shap_mean_abs', 'rank_shap', '全局平均绝对SHAP', '原分析测试样本的平均绝对归因值；不表示当前小时的局部贡献。'),
    'gain': ('gain', 'rank_gain', '树模型分裂增益', '原模型内部累计分裂增益，尺度依赖模型；不能跨模型比较或当作业务贡献率。'),
}


def _number(value):
    try:
        v = float(value)
        return v if math.isfinite(v) else None
    except (ValueError, TypeError):
        return None


def _page(items, page, query):
    found = [r for r in items if query.casefold() in r['name'].casefold()]
    return {'items':found[page*5:page*5+5], 'total':len(found), 'page':page,
            'page_size':5, 'pages':(len(found)+4)//5}


def _archive(root, module, model, fields, method):
    files = {key:checked_file(root,*ref) for key,ref in ASSETS.items()}
    summary = json.loads(files['summary'].read_text(encoding='utf-8'))
    original = summary['modules'][MODULE[module]]
    with files['ranking'].open(encoding='utf-8-sig', newline='') as f:
        raw = [r for r in csv.DictReader(f) if r['module']==MODULE[module]]
    names = [r['feature'] for r in raw]
    if len(names)!=original['feature_count'] or len(set(names))!=len(names):
        raise ValueError('原分析行数或特征存在重复，未展示排名')
    if any(r['model']!=original['model'] or r['target']!=original['target'] or r['family']!=original['family'] for r in raw):
        raise ValueError('原分析结果与摘要模型合同不同，未展示排名')
    manifest = model['manifest'] if model else {}
    dictionary={}
    if manifest.get('feature_dictionary'):
        ref=manifest['feature_dictionary']
        dictionary=json.loads(checked_file(root,ref['path'],ref['sha256']).read_text(encoding='utf-8'))['features']
    reasons = ['原分析脚本另行拟合估计器，没有与当前运行相同权重的证明']
    if manifest.get('framework')!=original['family']:reasons.append('模型框架不同')
    if manifest.get('algorithm')!=original['model']:reasons.append('算法标识不同，未推定等价')
    if set(manifest.get('feature_names',[]))!=set(names):reasons.append('实际特征集合不同')
    if manifest.get('training_range',{}).get('rows')!=original['train_rows']:reasons.append('训练样本数不同或未登记')
    if manifest.get('evaluation_range',{}).get('model_metric_rows')!=original['test_rows']:reasons.append('评估样本数不同或未登记')
    value_key,rank_key,title,note = METHODS[method]
    rows=[]
    for r in raw:
        rank=_number(r[rank_key]);value=_number(r[value_key])
        if rank is None or rank<1 or not rank.is_integer() or value is None:
            raise ValueError('原分析排名或数值无效，未用零替代')
        label,_,_=views.feature_name(r['feature'],fields)
        label=dictionary.get(r['feature'],{}).get('name',label)
        rows.append({'name':label,'value':value,'rank':int(rank),
                     'uncertainty':_number(r.get('permutation_mae_increase_std')) if method=='permutation' else None})
    rows.sort(key=lambda r:r['rank'])
    lines=files['script'].read_text(encoding='utf-8').splitlines()
    return {
        'state':'independent_research','name':'独立历史模型全局分析','matches_current_model':False,
        'local_attribution':False,'reasons':reasons,'method':method,'method_name':title,'note':note,
        'unit':'模型增益单位' if method=='gain' else ('MW' if module.startswith('pv') else '美元/MWh'),
        'sample_count':original['test_rows'],'training_samples':original['train_rows'],
        'feature_count':original['feature_count'],'analysis_model':original['model'],
        'dataset_range':{'start':summary['start'],'end':summary['end'],'rows':summary['rows']},
        'dataset_identity':'原摘要记录了数据范围和路径，未保存分析时的数据哈希；不能证明与当前来源内容相同',
        'evidence':[{'name':'原分析方法说明','kind':'original_script','excerpt':'\n'.join(lines[1:9]),
                     'line_start':2,'line_end':9,'sha256':ASSETS['script'][1]},
                    {'name':'原结果摘要','kind':'original_summary','target':original['target'],
                     'permutation_repeats':summary['permutation_repeats'],'shap_sample_size':summary['shap_sample_size'],
                     'sha256':ASSETS['summary'][1]},
                    {'name':'原始完整因素排名','kind':'original_result','sha256':ASSETS['ranking'][1]}],
        'top':rows[:10], 'rows':rows,
    }


def evidence(path, body, *, page=0, query='', method='permutation', input_page=0, input_query='', index=None, access=None):
    services._access(access)
    services._body(body)
    if method not in METHODS:raise ValueError('请选择已保存的分析方法')
    if not isinstance(page,int) or isinstance(page,bool) or page<0 or not isinstance(input_page,int) or isinstance(input_page,bool) or input_page<0:raise ValueError('请选择有效页码')
    if not isinstance(query,str) or not isinstance(input_query,str) or max(len(query),len(input_query))>120:raise ValueError('搜索内容过长')
    if index is not None and (not isinstance(index,int) or isinstance(index,bool) or index<0):raise ValueError('请选择有效输入项')
    if body.get('family','registered_supervised')!='registered_supervised':raise ValueError('此因素入口对应已登记监督模型；其他模型请查看其独立输入合同')
    with opened(path) as c:
        scope,ctx,s,model,run,baseline=services._selection(c,body,require_model=False)
        if model and run and model['id']!=run['model_id']:raise ValueError('输入解释须绑定保存运行自身的模型，不接受替换')
        result={'scope':scope,'module':body['module'],'run_id':run['id'] if run else None,
                'model_id':model['id'] if model else None,'local_attribution':False,
                'background_correlation':{'state':'not_computed','note':'背景数据不等于模型贡献；未生成新的相关分析'},
                'global_analysis':{'state':'withheld','name':'独立历史模型全局分析','reason':'严格截止模式不提供使用事后标签的全局分析'},
                'current_inputs':{'state':'missing','name':'当前输入窗口','groups':[], 'features':_page([],input_page,input_query),'window':None}}
        if scope['mode']!='strict':
            try:
                archive=_archive(Path(s['metadata']['asset_root']),body['module'],model,s['metadata']['fields'],method)
                rows=archive.pop('rows');archive['features']=_page(rows,page,query);result['global_analysis']=archive
            except (ValueError, OSError, KeyError, TypeError, json.JSONDecodeError):
                result['global_analysis']={'state':'unavailable','name':'独立历史模型全局分析','reason':'已登记原分析文件缺失、内容校验失败或合同不完整；当前输入仍可独立查看'}
        if not model:return result
        start=scope.get('selected_start')
        if not start:
            result['current_inputs']['reason']='选择主曲线中的一个小时，即可核对实际输入及窗口'
            return result
        if index is not None and index>=len(model['manifest']['feature_names']):raise ValueError('此输入项不存在')
        report=services.read_inputs(path,body,access)
        items=[];window=None;state=report.get('state','missing');note=report.get('reason','')
        if report.get('snapshots'):
            snapshot=report['snapshots'][0]
            items=snapshot['items'];state=report['kind'];note='按该运行或所选固定版本读取；输入值不是贡献值'
            for item in items:
                _,_,transform=views.feature_name(model['manifest']['feature_names'][item['index']],s['metadata']['fields'])
                item['transform']=transform
                item['group']='历史窗口' if transform.get('kind') in ('lag','rolling') else '周期或当前输入'
        elif scope['mode']!='strict' and run and run['origin']=='recorded':
            valid,_=services._source_assets(s)
            end=instant(datetime.fromisoformat(start)+timedelta(hours=1))
            if valid['ready'] and end<=scope['cutoff']:
                try:
                    detail=views.inputs(c,s['id'],body['module'],start,index,run['id'])
                    items=detail['items'];window=detail['window'];state='retrospective_reconstruction';note=detail['status']
                    if window:window['local_attribution']=False
                except (ValueError, OSError, KeyError):
                    note='当前固定运行的输入原件尚不可核验，未改用其他模型的输入'
            else:note=valid['reason'] if not valid['ready'] else '所选小时尚未到观测截止，未展示事后重建输入'
        if items and index is not None and window is None and scope['mode']!='strict' and run:
            valid,_=services._source_assets(s)
            if valid['ready'] and instant(datetime.fromisoformat(start)+timedelta(hours=1))<=scope['cutoff']:
                try:
                    window=views.inputs(c,s['id'],body['module'],start,index,run['id'])['window']
                    if window:
                        window['item']=items[index]
                        window['local_attribution']=False
                except (ValueError,OSError,KeyError):pass
        if items and index is not None and window is None:
            # Snapshot values are safe through read_inputs validation; raw windows
            # require separate availability proof and are not silently reconstructed.
            window={'item':items[index],'points':[],'source_available':False,
                    'note':'固定输入值已保留；原值窗口需在原输入详情按同一运行核对','local_attribution':False}
        groups=[]
        for group in dict.fromkeys(x['group'] for x in items):
            group_items=[x for x in items if x['group']==group]
            groups.append({'name':group,'count':len(group_items),'available_count':sum(x.get('value') is not None for x in group_items)})
        for item in items:
            item['jump']={'module':body['module'],'selected_start':start,'run_id':run['id'] if run else None,'index':item['index']}
        result['current_inputs']={'state':state,'name':'当前输入窗口','note':note,'groups':groups,
                                  'features':_page(items,input_page,input_query),'window':window,'local_attribution':False}
        return result
