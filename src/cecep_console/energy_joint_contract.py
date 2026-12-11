"""Versioned, frozen multivariate quantity/price graph over the approved source."""
import json
import hashlib
from pathlib import Path
from .energy_intraday_forecaster import FEATURES as INTRADAY,WEIGHT_SHA,REVISION

PROTOCOL='timesfm3_supply_to_price_graph_v2'
LEGACY_PROTOCOL='timesfm3_causal_quantity_price_graph_v1'
READABLE_PROTOCOLS=(LEGACY_PROTOCOL,PROTOCOL)
DAY_CONTEXT=336
UPDATE_CONTEXT=168
BASELINE_DAYS=8
SUPPLY='coupled_solar_supply_mw'
PRICE='coupled_day_ahead_price'
REVISION_SIGNAL='coupled_power_revision_mw'
DAY_POWER=['solar_actual_mw_clean_lag_24h','solar_actual_mw_clean_lag_72h','solar_actual_mw_clean_roll_24h_std','direct_radiation','solar_actual_mw_clean_lag_48h','solar_actual_mw_clean_lag_168h','solar_actual_mw_clean_roll_24h_mean','shortwave_radiation','hour_sin','hour']
DAY_PRICE=['dam_lmp_lag_24h','net_load_da_forecast_mw','dam_lmp_roll_24h_mean','renewable_da_forecast_mw','dayofweek','solar_da_forecast_mw','net_load_actual_mw_lag_24h','hour','dam_lmp_roll_24h_std','load_da_forecast_mw','dam_lmp_energy_lag_24h','wind_da_forecast_mw','dam_lmp_congestion_roll_24h_mean','load_actual_mw_roll_48h_mean','load_actual_mw_lag_24h','dam_lmp_lag_168h','shortwave_radiation','dam_lmp_congestion_roll_24h_std']
FEATURES={'pv_seed':DAY_POWER,'pv_day':DAY_POWER,'price_day':DAY_PRICE+[SUPPLY],
          'pv_update':INTRADAY['pv_update'],'price_update':INTRADAY['price_update']+[REVISION_SIGNAL],
          'price_predeclaration':INTRADAY['price_update']+[SUPPLY]}
TARGETS={'pv_seed':'solar_actual_mw_clean','pv_day':'solar_actual_mw_clean','price_day':'dam_lmp',
         'pv_update':'intraday_residual_target_mw','price_update':'rt_minus_da_lmp','price_predeclaration':'rt_minus_da_lmp'}
LABELS={SUPPLY:'协同光伏供给预测',PRICE:'协同日前价格反馈',REVISION_SIGNAL:'协同出力修订差量'}
BUILDERS={
 'generation_two_stage_gpu.py':('present','add_time_features','add_lag_and_roll_features','build_frame'),
 'price_spread_retrain_gpu.py':('unique_present','add_time_features','add_supply_features','add_lag_roll_features','build_frame'),
 'train_and_evaluate.py':('add_time_features',),
 'train_modular_pipeline.py':('add_supply_demand_features',),
 'spread_deep_dive.py':('add_spread_features',),
}

def implementation_hash():
    root=Path(__file__).parent
    files=('energy_joint_contract.py','energy_joint_inputs.py','energy_joint_native.py','energy_joint_registry.py','energy_joint_engine.py')
    return hashlib.sha256(''.join(hashlib.sha256((root/name).read_bytes()).hexdigest() for name in files).encode()).hexdigest()

def contract_issue(model):
    m=model.get('manifest',{});role=m.get('joint_role')
    if m.get('joint_protocol') not in READABLE_PROTOCOLS:return '量价协同模型协议未登记'
    module='pv_day' if role=='pv_seed' else 'price_update' if role=='price_predeclaration' else role
    if role not in FEATURES or model.get('module')!=module:return '协同任务与登记角色不一致'
    names=DAY_POWER+[PRICE] if role=='pv_day' and m.get('joint_protocol')==LEGACY_PROTOCOL else FEATURES[role]
    if m.get('feature_names')!=names or m.get('output_target')!=TARGETS[role]:return '协同模型的特征顺序或目标不一致'
    if m.get('checkpoint_revision')!=REVISION or m.get('native_artifact',{}).get('sha256')!=WEIGHT_SHA:return '协同模型的冻结权重版本不一致'
    if m.get('day_context')!=DAY_CONTEXT or m.get('update_context')!=UPDATE_CONTEXT or m.get('baseline_history_days')!=BASELINE_DAYS:return '协同输入窗口或基线历史协议不一致'
    if m.get('future_input_policy')!='known_or_frozen_upstream_otherwise_historical':return '协同模型的未来信息资格协议不一致'
    if set(m.get('builder_sources',{}))!=set(BUILDERS):return '协同模型缺少原纯特征工序'
    return None

def active(c,models):
    graphs=set()
    for module in ('pv_day','price_day','pv_update','price_update'):
        row=c.execute('SELECT * FROM energy_model WHERE id=?',(models.get(module),)).fetchone()
        if not row:return False
        model={**dict(row),'manifest':json.loads(row['manifest'])}
        if contract_issue(model):return False
        graphs.add(model['manifest'].get('joint_graph_key'))
    return len(graphs)==1 and None not in graphs
