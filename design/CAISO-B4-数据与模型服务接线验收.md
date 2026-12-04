# B4数据与模型业务服务

本批是可执行产品代码与接口，尚不表示正式场站已接入或真实模型新推理已通过。训练、RSI、下载数据或权重均未执行。

## 独立文件

- `energy_ingest.py`、`energy_ingest_api.py`、`008_data_events.sql`、`test_energy_ingest.py`。
- `energy_model_services.py`、`energy_model_services_api.py`、`test_energy_model_services.py`。
- `EnergyDataIntake.tsx`、`styles/energy-data-intake.css`。
- `tests/test_energy_workflow.py`、`test_energy_snapshots.py`仅纠正软件夹具的价格/功率/温度单位，不修改真实资料，也不为通过测试放宽生产资格。

006与008均按当前文件冻结；007和独立观测资格helper属于其原有实施范围，不在本批改写。

## 数据通道

挂载`energy_ingest_api.attach(app,path,report_access,actor)`。

API统一在`/api/v1/energy/data`下：

- GET `assets`：只列已授权归档资产标识，不接受页面文件路径/URL。
- POST `previews`：真实原件预检并登记逐行错误、质量、映射和变更范围。
- POST `corrections/preview`：当前源、原时段、已登记数值字段及明确依据形成研究修正预检。
- GET `previews/{id}?page=0&change_page=0`：问题、前后值各自分页；恢复预检类型、原范围、具体修正及已应用回执。
- POST `previews/{id}/confirm`：明确确认、预检哈希、基础来源和理由；数据校验、建新源、影响关系和任务处于同一事务。
- GET/POST `issues`、POST `issues/{id}/opinion`：同点问题、意见和明确修正后的独立复查。
- GET `versions/impacts/tasks/capabilities`：版本、实际影响、待办及分项能力。

新源保留原件及原始JSON，人工值放在明确研究派生的数值层，记录真实创建/知悉时间，不补造历史发布时间。不复制旧model/run/snapshot/prediction。相同原件没有变化时只记核验，不造空来源或待办。

影响计算消费已核验原特征及窗口；确切的中间净负荷依赖只在对应原脚本SHA下展开，不猜其他版本。真实副本验证定位了32个既有运行和2份方案。任务记录不等于输入已重建或模型已重跑。

组件：

```tsx
<EnergyDataIntake ctx={ctx} selected={selected} field={chosenRawField}
 issueId={selectedIssueId} initialPreviewId={restoredPreviewId}
 openSource={selectExplicitSource} changed={reloadRelatedResults}/>
```

`field`为原值区已选字段`{key,name,unit,value}`；不另要求用户重选一串字段。原件核验不依赖此字段。新版本由用户明确打开，不自动让主业务跳到没有预测的派生来源。恢复已应用预检会回到真实新来源与复查；恢复待确认修正先展示保存的前后值、依据及原范围，不用当前全局点的表单冒充原提案。

## 模型业务服务

挂载`energy_model_services_api.attach(app,path,report_access,actor)`。路径`/api/v1/energy/model-services`：GET目录；POST `inspect/results/inputs/compare/prepare/execute`；GET `receipts/{id}`及`receipts/{id}/results`；POST `receipts/{id}/retry`。

读原结果、原输入追溯、重建输入、实际新推理分开。动态资格检查登记状态、原生文件/hash、完整验证回执、源合同、窗口、快照和基线。新派生来源不因同名字段/相同资产目录复用父源缓存或预测。缺登记的模型仍返回分项缺项，不选择父模型填满。

共享TimesFM主体及四任务、当前四个监督变体分别登记。原8810条共享模型记录不叫本次推理，也不宣称覆盖全年。价格修正若明确加上另一固定日前基线，采用价标记为组合研究派生；原始价差和原目标分位仍保留，不能改叫原TimesFM完整实时价预测。

后台分派接法（当前共享源码已出现该接线）：

```python
BOUND_MODEL_SERVICE_PROTOCOL = 'bound_model_job_v1'
# run_one已经取得当前job与lease，解出b后，放在旧latest路径前：
if b.get('kind') == 'bound_model_inference':
    from .energy_model_services import run_bound_job
    return run_bound_job(path, job, lease)
```

执行必须有已保存bundle；委托明确模型、基线、源、窗口及输入快照。执行前重新检查权限、哈希和租期。失败重试生成独立回执，重复恢复幂等，新增全局模型/基线不替换原委托。不支持的窗口不靠未来独立回放伪装修订，也不覆盖过去已发点或原基线。

真实新推理仍依赖可加载权重及相应资格。主worker接线已由软件夹具沿真实`run_one`分派验证，原生caller在此测试中明确mock，不能据此宣称真实模型已运行或许可已批准。

## 独立实际资格

方案对照和模型结果/比较统一消费`energy_observations.observation_values(metadata,values)`，再分别检查观察截止。人工研究修正、源预报、历史再分析不当作独立实际；不从父来源补值。原价差缺失时，不在结果读取接口悄悄重算并冒充原观测。

原先保存复盘按自身快照读取，不被新全局结果重写。新真实观测合同和新实际截止仍须显式选择；研究输入与独立实绩是两回事。

## 实际验证与边界

- 本批域模块加工作流、输入及观测资格合跑131项通过；三个独立操作组件严格TS通过。
- GB10 `runtime/acceptance/b4-data-qa/final_receipt.json`：真实24144小时×61列预检、重入无空版本、单点派生、明确影响、原记录保护及越界symlink拒绝；未知依赖0。临时库已删除。
- GB10 `runtime/acceptance/model-service-contract-check/receipt.json`：真实目录及一个TimesFM主体四任务/8810历史行核验，只读，没新模型执行。
- `runtime/comparisons-ui/data-receipt.json`：真实认证API的软件夹具中完成预检、确认、问题、研究派生及复查；不是正式站点截图。
- `runtime/data-intake-recovery-audit/after-receipt.json`：独立浏览器确认预检恢复、新版定位、复查及迟到回包问题已关闭。
- `runtime/model-fixed-recovery-audit.json`、`derived-model-guard-audit.json`：固定委托恢复、无bundle阻断、派生来源不复用旧输入/输出；软件fixture与mock caller，不是真实权重推理。
- 本批测试服务18531/18534与测试浏览器已关闭；原生产数据、人审、原件、权重和私有配置未由本批写入。

最终发布还必须按实际来源数量验收，不能保留`source_count==1`；默认主业务选择就绪或明确选择的版本，不自动取最新未准备来源。正式登录全流程和真实模型新推理属于不同验收，不以软件夹具或只读资产核验替代。
