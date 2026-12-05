# 前端时间与业务操作 Harness

本模块约束现有CAISO工作台的日期、记录范围和业务入口。沿已确定的产品结构迭代，不另造演示产品。训练、RSI、数据下载与真实经营确认不因界面提交得到授权。

执行位置遵循[本地开发、GitHub同步与服务器运行 Harness](development-deployment.md)：本地编辑并推送GitHub，服务器同步同一提交后执行本模块的检查。

## 时间与范围

- **TIME01**：业务日、资料观察截止、原决策截止、实绩观察截止、模拟业务时钟和真实执行时间分别命名。UTC原生计算保持不变；当地时间附时区，不能用本机时区补造发布时间。
- **TIME02**：一页只有一个全局业务日选择。各页共用时间区；方案显示固定截止和覆盖范围，复盘的观察范围、模型目标窗口、业务时钟推进和经验适用日期属于不同操作，分别保留，不能合成一个会覆写旧记录的控件。
- **SCOPE01**：日期／版本／来源联动按用户意图处理，旧方案、旧风险与旧复盘保持原范围。迟到响应只回原对象；跨日、夏令时、同一时点不同UTC写法必须验证。
- **HISTORY01**：目标日前的日期默认是历史记录，只显示保存预测、真实实绩与事后偏差，不显示当前待处理风险。目标日只采用本轮仿真新结果及按时钟揭示的真实数据；未执行成功不改读原D日曲线。历史方案只读，保存的分析与复盘作为记录回看，不重新变成当前采用待办。 用户已明确日前出力、日前电价读取固定保存版：日前页与总览的日前视图可独立读取原保存预测，必须标明历史研究及发布时间未证实；不触发新模型任务，不将参考注入本轮预测、执行方案或完成计数。日内任务仍只接受本轮合格模型与基线。

## 入口与呈现

- **ACTION01**：同一页面、同一对象、同一动作保留一个清楚入口；不同页面的必要返回／上下游定位可以保留。模型输入与基础资料是不同层，分别从唯一的输入入口及关联数据／运行数据进入。
- **ACTION02**：风险统计不是第二个处理按钮；零待办不摆不可用按钮。方案统一入口；主建议／备选保留内容，去掉跳相同标签的重复按钮。确认区展开后不再显示重复打开确认区的按钮。
- **ACTION03**：总览聚焦预测结果，只提示实际触发的风险或缺项；未归档草稿不能自动计为待办。风险与缺项在右侧查看，图表上方不重复显示分类计数及右栏引导小字。总览与四个核心预测入口均不放“本轮逐时数值”表或逐时明细开关，共用组件也不保留可重新开启的分支；数值沿曲线点选和同点详情查看，复盘、运行数据的必要明细分别保留。四核心顶部只保留量价联动、关联数据、历史结果；删除预测依据、独立风险、预测运行三个页签，风险从同点右栏进入，预测沿已有自动流程运行；人工采用与确认放“量价方案”；所用数据沿关联数据、运行数据查看。数据来源与原生单位放运行数据及图表，不占每页独立来源栏。
- **REGRESSION01**：保留资料日（UTC）、运行时间（北京时间）和右侧状态的一行时间区；总览整页在四功能、历史和当前运行模式下均不得追加逐时底表，也不能用CSS隐藏旧路径。
- **UI01**：核心结果、所选时段判断和必要动作在桌面首屏可见。按1280×720、1440×810、1720×720及375窄屏检查；整页滚动，无表内纵向滚动。不能靠缩小正文、隐藏必要信息或仅验证画布存在来通过检查。
- **EVIDENCE01**：原模型、采用值、源预报、实际观测及金额分开。软件夹具不能证明真实新推理、真实人审或正式结算；缺资料只阻断对应分项。

## 每次相关提交如何自动分析与调整

1. 本地`git commit`只提交源码，项目钩子只提示服务器验证流程，不运行项目检查。推送GitHub并同步服务器后，在干净候选中按该提交源码识别界面／时间／Harness影响，生成服务器`runtime/harness/reviews/`收据，不读取或输出凭据。
2. 从实际App的相对导入关系追踪当前界面，并核对下列职责合同。已登记但尚未接主入口的分支明确标识，不冒充上线功能；新增可达时间控件未声明职责、数量不符或引用缺失会指出具体文件。开发者把可复用规则合并到本模块，不为每个问题新增一份Harness。
3. 控件覆盖表在服务器核验；需要同步时，仅在服务器隔离目录更新受限生成区，导出差异回本地提交，再经GitHub同步。不会自动暂存、覆盖人工规则段或用未提交代码冒充已检查版本。
4. 在服务器候选中执行合同中的检查；临时文件和产物留在服务器授权目录。规则已覆盖的普通改动不机械重写AGENTS。
5. 静态分析不能代替业务判断：提交者仍须按本模块回顾新缺口，并将跨日期、重复入口及实际页面反例加入检查。视觉／接口／真实模型／生产发布分别说明，不把其中一项当成全部完成。

已有项目pre-commit代理继续保留，仓库钩子改为提示模式；已有其他钩子不覆盖。安装工具不用于在本地执行项目检查。

服务器正常核验：`python scripts/review_project_harness.py --worktree --check`；需更新覆盖表时，在服务器隔离目录使用`--worktree --sync --check`，将生成差异带回本地提交。同步后的服务器没有本地暂存改动，不能用空的`--staged`结果冒充提交已验证。报告生成在服务器忽略目录，不改业务库、不发送消息、不启动训练。

## 可执行职责合同

```json
{
  "version": 1,
  "checks": ["scripts/test_energy_time_context.mjs", "scripts/test_energy_forecast_presentation.mjs", "scripts/test_energy_record_scope.mjs", "scripts/test_energy_input_presentation.mjs", "scripts/test_energy_entry_hierarchy.mjs"],
  "time_controls": {
    "apps/web/src/EnergyTimeContext.tsx": {"date": {"count": 1, "role": "全局业务日"}, "datetime-local": {"count": 1, "role": "独立复盘观察截止"}},
    "apps/web/src/EnergyWorkspace.tsx": {"month": {"count": 1, "role": "历史月份筛选"}},
    "apps/web/src/EnergyBasicData.tsx": {"date": {"count": 2, "role": "独立基础数据历史范围起止"}},
    "apps/web/src/EnergyBusinessClock.tsx": {"datetime-local": {"count": 1, "role": "服务端核验后的业务时钟推进"}},
    "apps/web/src/EnergyModelOperations.tsx": {"datetime-local": {"count": 2, "role": "模型目标窗口起止"}},
    "apps/web/src/EnergyExperienceManager.tsx": {"date": {"count": 2, "role": "经验适用起止日期"}}
  }
}
```

## 自动同步的控件覆盖表

<!-- project-harness:time-controls:start -->
| 控件所属文件 | 类型 | 数量 | 业务职责 | 入口状态 |
|---|---|---:|---|---|
| `apps/web/src/EnergyBasicData.tsx` | date | 2 | 独立基础数据历史范围起止 | 当前入口可达 |
| `apps/web/src/EnergyBusinessClock.tsx` | datetime-local | 1 | 服务端核验后的业务时钟推进 | 当前入口可达 |
| `apps/web/src/EnergyExperienceManager.tsx` | date | 2 | 经验适用起止日期 | 当前入口可达 |
| `apps/web/src/EnergyModelOperations.tsx` | datetime-local | 2 | 模型目标窗口起止 | 当前入口可达 |
| `apps/web/src/EnergyTimeContext.tsx` | date | 1 | 全局业务日 | 当前入口可达 |
| `apps/web/src/EnergyTimeContext.tsx` | datetime-local | 1 | 独立复盘观察截止 | 当前入口可达 |
| `apps/web/src/EnergyWorkspace.tsx` | month | 1 | 历史月份筛选 | 当前入口可达 |
<!-- project-harness:time-controls:end -->
