# B2/B3可执行模块接线与验收

2026-12-04。本批已实现独立领域模块、认证路由和必要操作组件；未独立提交或发布，主入口仍由统一施工会话接线。不能将本文或隔离验收当作正式电厂业务完成证明。

## 本批文件

- `src/cecep_console/energy_strategies.py`：结构化采用规则、明确研究边界、程序及参数版本。
- `src/cecep_console/energy_comparisons.py`：真实候选、项目A/B/C定义、共同样本差量、固定快照、风险处理记录。
- `src/cecep_console/energy_comparisons_api.py`：独立认证路由。
- `src/cecep_console/energy_rules.py`、`energy_rules_api.py`：资料角色、角色过滤检索、适用检查、执行回执、方案采用关系、规则变更及复核待办。
- `src/cecep_console/energy_sql/006_business_decisions.sql`：13张关联表，追加保护、同源/固定对象检查、真实祖先版本影响链。
- `apps/web/src/EnergyComparisons.tsx`、`styles/energy-comparisons.css`：技术参考/ABC、明确边界候选、图点详情、固定快照选择与保存。
- `apps/web/src/EnergyRuleChecks.tsx`、`styles/energy-rule-checks.css`：条件核验、空参数起步的电量/毛额研究测算、回执保存及显式加入方案依据。
- 六份专项测试：`test_energy_strategies.py`、`test_energy_comparisons.py`、`test_energy_comparisons_api.py`、`test_energy_rules.py`、`test_energy_rules_api.py`、`test_energy_decision_integration.py`。

原001—005迁移未改。006现已冻结，按energy_store归一化换行的SHA256为`a25d686ad61eb3a1c92509e83140244836598abd59c39a8c12ba1bd735ae8011`，共13张关联表；冻结清单见`runtime/b2-b3-frozen-manifest.json`。007由统一施工会话持有，008由独立数据通道代理持有。

## 接入口

在现有应用创建流程中挂载，使用现有身份和内部资料权限，不新建弱权限入口：

```python
from .energy_comparisons_api import attach as attach_comparisons
from .energy_rules_api import attach as attach_rules
attach_comparisons(app, path, report_access, actor)
attach_rules(app, path, report_access, actor)
```

两模块均支持在旧API和SPA兜底之后挂载，会将具体路由移至兜底之前。写操作检查同源、认证身份及编辑权限；正式规则登记另要求发布权限。

已有方案内容区可嵌入：

```tsx
<EnergyComparisons ctx={boundContext} planId={p.id}
 selected={selected} choose={choose} revision={revision}
 reviewId={selectedReview?.id} observedUntil={selectedReview?.observed_until}/>
<EnergyRuleChecks ctx={boundContext} planId={p.id}
 selected={selected} choose={choose} stage={p.purpose}
 archived={!!p.archive} revision={revision} changed={changed}/>
```

`boundContext`须来自该方案的原bundle，包含source/day/cutoff/mode/context_key及bundle_id；不能传最新全局模型范围解释旧方案。`reviewId`与`observedUntil`仅在明确选择复盘快照时传入，并必须对应同一方案；普通方案对照不默认选最新复盘。

所有POST沿用`{key,payload}`。比较预览不写库；保存传预览返回的`preview_hash`，拒绝过期范围。确认归档仍由已有方案页显式操作。

## 关键接口

| 接口 | 用途 |
|---|---|
| GET/POST `/api/v1/energy/strategies` | 搜索分页、登记明确采用规则 |
| POST `/api/v1/energy/comparisons/preview` | 只读计算技术参考和ABC缺项 |
| POST `/api/v1/energy/comparisons` | 固定比较快照，不覆盖方案 |
| GET `/api/v1/energy/comparisons/{id}` | 重读原快照及计算口径 |
| GET `/api/v1/energy/plans/{id}/comparisons` | 原方案对照记录，独立分页 |
| POST `/api/v1/energy/comparison-risk-actions` | 绑定真实依据的人工处理记录 |
| GET `/api/v1/energy/rules` | 原文角色、规则版本和登记程序 |
| POST `/api/v1/energy/rules/search` | 按角色/权限/来源/时点先过滤，再走全文和语义渠道 |
| POST `/api/v1/energy/rules/preview`、`execute` | 预核验、保存真实执行或阻断回执 |
| GET `/api/v1/energy/rules/receipts` | 回执摘要分页 |
| POST `/api/v1/energy/rules/receipts/{id}/bind` | 明确理由后加入未归档方案采用关系 |
| GET `/api/v1/energy/rules/receipts/{id}/relations` | 原文、条件、输入、程序、执行、输出、方案及后续影响的实际关系 |
| POST `/api/v1/energy/rules/register`、`{id}/withdraw` | 追加版本、撤回并定位真实依赖 |
| GET `/api/v1/energy/rules/impacts` | 规则变更复核待办 |
| POST `/api/v1/energy/rules/impacts/{id}/resolve` | 追加人工复核意见 |

完整字段由两个领域模块定义。规则目录和回执每页5项；比较/策略每页5项；两个操作组件均有独立页码和受控选择。

## 已做实的业务边界

1. A只能来自已核验企业原预测及企业原策略，CAISO源预报不能冒充A。B只用项目模型功率并保持同一企业策略，不能混入人工功率。C可用真实成功智能体方案或已保存人工参考形成研究采用规则，明确不宣称已证实最优策略或正式交易。
2. 当前资料自然缺企业A和原策略时，仅对应组及比较分项缺失；原模型、修订、人工参考及显式研究边界候选仍可查看。没有默认申报比例或费用。
3. 比较固定真实run、strategy和候选外键，分别保存参考差量及同目标共同样本误差。价格按日前/实时目标区分。误差减少不换算为收益。
4. 规则检查输出适用、不适用或缺条件。正式主体资格须有已核验的结构化原文结论，文字里出现主体名称和类型不代表有资格。
5. 研究电量/毛额参数为空起步，每项明确值、单位和来源或假设。负价格保留；估算电量不冒充计量，毛额不冒充净收益。严格模式下，显式数学假设不提升为事前运营输入资格。
6. 普通执行只保存独立回执，不自动变成方案原依据。显式`bind`只允许未归档方案、同源同运行；归档后可做独立核查，不能补写原采用边。
7. 撤回规则会沿真实原采用边及`parent_id`人工版本链生成复核事项，并关联这些版本的复盘经验。只读检查过规则但未采用的无关方案不产生影响。
8. 关系接口中的后续规则变更是当前审计关系，标记`temporal_use=current_audit_not_original_scope_inputs`；不能当作原严格截止时已经知道的信息。
9. 原文撤回不会清空其他程序和历史回执。项目要求资料不进入官方规则检索。已修连续中文短词无FTS命中时漏查，匹配仍只在角色和权限已过滤的正文中进行。已修撤回后旧回执仍能新增采用、编辑权限撤回/替代正式规则、嵌套非法参数产生技术500，以及切换回执后迟到成功提示误写当前画面。

## 方案、智能体和经验接线注意

- 新Agent读工具可直接消费`comparisons.preview`和`rules.preview/search_knowledge`，保留固定bundle和实际访问身份。不能让大模型自由填写默认参数后将其当作用户已确认依据。
- `rules.execute`写回执；`bind_to_plan`是显式采用操作，不代表归档或交易。不能在已有SQLite写事务内再次调用会新开写连接的领域命令。
- `rules.evidence_facts`只能传由`get_receipt`读取并核验的真实保存对象，不接页面自报report或伪造回执编号。
- 已有归档的`evidence_json`和哈希不回填。采用关系有追加保护及归档后禁止新增；若后续扩展新归档哈希口径，需要版本化，不重算旧哈希。
- B5经验适用过滤应读取本批尚待复核的规则影响状态；不能把待复核案例当成已确认有效策略。本批不执行训练或RSI。

## 验收证据与剩余发布动作

- 52项本批专项通过；两个组件严格TypeScript检查通过。
- `runtime/energy-decision-integration-receipt.json`：显式软件夹具的规则执行/采用、比较、两级人工版本、归档、部分实绩复盘、uncertain经验、撤回与后代复核；原192条预测、旧比较、旧回执与归档哈希不变。
- GB10 `runtime/acceptance/b2-decision-qa/report.json`和`candidate_links_report.json`：真实CAISO临时副本的12/24观察范围、技术/C参考及候选真实外键，生产库未写。
- `runtime/b3-real-domain-receipt.json`与GB10 `runtime/acceptance/b3-decision-qa/report.json`：真实固定功率532.5351257324219MW对应原1小时估算为相同数值MWh；三份项目原文双路检索命中4项，官方角色命中0，原值和人审记录未变。临时库已删除。
- `runtime/comparisons-ui/receipt.json`、`rules-receipt.json`：真实认证API和明确软件夹具的页面操作、候选登记/固定保存、规则回执保存/采用、负价计算和分页通过；非正式页面截图。18531测试进程及测试浏览器已关闭。
- `runtime/decision-interface-recheck.json`与`runtime/decision-ui-audit/after-receipt.json`：上述权限、失效采用、非法类型及迟到回包问题已由独立代理实际复现后复测关闭，原失败证据保留。
- 正式HTTP环境另发现已有共用入口直接调用`crypto.randomUUID()`：`runtime/business-http-capabilities.json`实测8503地址为非安全上下文，该方法不存在，`getRandomValues`可用。新组件已兼容，但共享`EnergyWorkspace/EnergyPlan/EnergyAgentAssistant`等旧操作仍需要统一修正后再验收，不能以localhost通过替代正式地址写操作验证。

接线、统一全量回归、正式登录用户流程、精确提交及8503发布仍由统一施工会话完成。本批未单独发布，未以软件夹具或临时副本冒充正式场站验证。
