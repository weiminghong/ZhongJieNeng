import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,readdirSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import ts from '../apps/web/node_modules/typescript/lib/typescript.js';
const require=createRequire(import.meta.url),root=fileURLToPath(new URL('../',import.meta.url));
const esbuild=require('../apps/web/node_modules/esbuild');
const source=readFileSync(new URL('../apps/web/src/presentation.ts',import.meta.url),'utf8');
const code=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.ESNext,target:ts.ScriptTarget.ES2022}}).outputText;
const {businessText,businessError,stateLabel}=await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'));
const internal='model_'+'a'.repeat(32),username='staff_user_991';
for(const value of [internal,'8c21e44e-c3f5-4e5e-a84a-1201ca8fac63','b'.repeat(64),'power_mw','{"user_id":"secret-record"}','```sql\nSELECT * FROM ml_model_registry\n```']){
 const result=businessText(value);assert.ok(!result.includes(value),value);assert.ok(!/SELECT|ml_model_registry|secret-record/.test(result));
}
for(const value of [new Error('Failed to fetch'),'Unexpected token < in JSON','HTTP 500 /home/priv/project/runtime/data/file.sqlite3','TypeError: unknown internal payload',{detail:'private'}]){
 const result=businessError(value);assert.ok(!/Failed to fetch|Unexpected token|HTTP 500|\/home\/|TypeError|private/.test(result),result);
}
assert.equal(stateLabel('unrecognized_internal_status'),'待核验');
assert.equal(businessText('实测功率 12.34 MW；电价 -50.00 元/MWh。'),'实测功率 12.34 MW；电价 -50.00 元/MWh。');
const output=path.join(root,'runtime','business-presentation-fixture.cjs');mkdirSync(path.dirname(output),{recursive:true});
esbuild.buildSync({stdin:{contents:`import React from 'react';import {renderToStaticMarkup} from 'react-dom/server';import AccountInfo from './AccountInfo';import {Status} from './components';import BoundedSelect from './BoundedSelect';export const account=renderToStaticMarkup(<AccountInfo account={{username:${JSON.stringify(username)},display_name:'张明',role_name:'内网工作台账号',enterprise_verified:false}} close={()=>{}} theme="standard-light" setTheme={()=>{}} logout={async()=>{}}/>);export const error=renderToStaticMarkup(<Status error="TypeError: runtime private payload"/>);export const picker=renderToStaticMarkup(<BoundedSelect value=${JSON.stringify(internal)}><option value=${JSON.stringify(internal)}>${internal}</option></BoundedSelect>);`,resolveDir:path.join(root,'apps/web/src'),loader:'tsx'},outfile:output,bundle:true,platform:'node',format:'cjs',jsx:'automatic',logLevel:'silent'});
const rendered=require(output);
assert.match(rendered.account,/张明/);assert.match(rendered.account,/退出登录/);assert.doesNotMatch(rendered.account,/staff_user_991|用户ID|登录账号/);
assert.doesNotMatch(rendered.error,/TypeError|private|重新加载/);
assert.doesNotMatch(rendered.picker,new RegExp(internal));assert.match(rendered.picker,/所选模型/);
for(const file of readdirSync(path.join(root,'apps/web/src')).filter(f=>f.endsWith('.tsx'))){
 const sourceText=readFileSync(path.join(root,'apps/web/src',file),'utf8');
 const tree=ts.createSourceFile(file,sourceText,ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);
 function inspect(node){
  if(ts.isJsxElement(node)){
   const tag=node.openingElement.tagName.getText(tree);
   if(tag==='select'&&file!=='BusinessSelect.tsx')assert.ok(!node.children.some(child=>/\.map\(/.test(child.getText(tree))),file+': dynamic options must use the bounded business control');
   if(['select','BoundedSelect','BusinessSelect'].includes(tag))for(let p=node.parent;p;p=p.parent)if(ts.isJsxElement(p))assert.ok(!['td','th'].includes(p.openingElement.tagName.getText(tree)),file+': selectors belong outside tables');
  }
  if(ts.isJsxAttribute(node)&&node.name.getText(tree)==='onClick'&&node.initializer&&ts.isJsxExpression(node.initializer)){
   const e=node.initializer.expression;if(e&&ts.isArrowFunction(e)&&ts.isCallExpression(e.body))assert.ok(!/^set(?:Rev|Revision)$/.test(e.body.expression.getText(tree)),file+': manual status refresh');
  }
  ts.forEachChild(node,inspect);
 }inspect(tree);
}
const controls=path.join(root,'runtime/business-controls-fixture.cjs');
esbuild.buildSync({stdin:{contents:`import React from 'react';import {renderToStaticMarkup as render} from 'react-dom/server';import BusinessSelect from './BusinessSelect';import {businessOptions} from './BoundedSelect';const many=Array.from({length:1000},(_,i)=><option key={i} value={'record_'+i}>第{i+1}个业务版本</option>);export const long=render(<BusinessSelect aria-label="业务版本" value="record_27">{many}</BusinessSelect>);export const short=render(<BusinessSelect value="false" onChange={()=>{}}><><option value="true">是 / 通过</option><option value="false">否 / 不通过</option></></BusinessSelect>);export const options=businessOptions(<><option value="">请选择</option><optgroup label="历史记录" disabled><option value="private_reference">旧版本</option></optgroup>{false}{many}</>).map(o=>({value:o.props.value,disabled:o.props.disabled,group:o.props['data-group'],label:o.props.children}));`,resolveDir:path.join(root,'apps/web/src'),loader:'tsx'},outfile:controls,bundle:true,platform:'node',format:'cjs',jsx:'automatic',logLevel:'silent'});
const lists=require(controls);assert.doesNotMatch(lists.long,/<select|<option|record_27/);assert.match(lists.long,/第28个业务版本/);assert.equal((lists.short.match(/<option /g)||[]).length,2);assert.match(lists.short,/value="false"[^>]*selected/);assert.equal(lists.options.length,1002);assert.equal(lists.options[1].value,'private_reference');assert.equal(lists.options[1].disabled,true);assert.equal(lists.options[1].group,'历史记录');
const flowFixture=path.join(root,'runtime/research-flow-fixture.cjs');
esbuild.buildSync({stdin:{contents:`import React from 'react';import {renderToStaticMarkup as render} from 'react-dom/server';import BusinessTable from './BusinessTable';import {Panel} from './components';import {WorkbenchNavigation} from './WorkspaceStructure';import ResearchParameterFields from './ResearchParameterFields';import {defaultPlanParameters,parametersReady,parameterPayload} from './BusinessPlanForm';export const navigation=render(<WorkbenchNavigation tab="raw" source="market:shandong" navigate={()=>{}} changeSource={()=>{}}/>);export const draft=render(<ResearchParameterFields value={defaultPlanParameters} change={()=>{}}/>);export const blankReady=parametersReady(defaultPlanParameters);export const table=render(<Panel title="独立分页检查"><BusinessTable><thead><tr><th>业务记录</th></tr></thead><tbody>{Array.from({length:1000},(_,i)=><tr key={i}><td>第{i+1}条业务记录</td></tr>)}</tbody></BusinessTable></Panel>);export {parameterPayload,defaultPlanParameters,parametersReady};`,resolveDir:path.join(root,'apps/web/src'),loader:'tsx'},outfile:flowFixture,bundle:true,platform:'node',format:'cjs',jsx:'automatic',logLevel:'silent'});
const flow=require(flowFixture);const navigation=flow.navigation.match(/<nav\b[^>]*>[\s\S]*?<\/nav>/)?.[0];assert.ok(navigation);assert.equal((navigation.match(/<button/g)||[]).length,7);assert.match(flow.navigation,/aria-label="打开页面导航"[^>]*aria-haspopup="dialog"/);for(const name of ['运行数据','日前预测核对','日内跟踪','量价方案','复盘与证据'])assert.ok(navigation.includes(name));assert.equal(flow.blankReady,false);assert.throws(()=>flow.parameterPayload(flow.defaultPlanParameters));assert.ok([...flow.draft.matchAll(/<input[^>]*type="number"[^>]*>/g)].every(m=>/value=""/.test(m[0])));assert.equal((flow.table.match(/<tr>/g)||[]).length,13);assert.match(flow.table,/共84页/);assert.match(flow.table,/1000条记录/);assert.doesNotMatch(flow.table,/第13条业务记录/);assert.equal(flow.parametersReady({...flow.defaultPlanParameters,bid_ratio:1,fee_yuan_mwh:-1,min_ratio:0,max_ratio:1.5,negative_power_handling:'clip_zero'}),false);
console.log('通过：账户、状态、选择区和异常信息不展示内部标识；业务数值及单位保留。');
console.log('通过：全部动态选择受限、表外筛选、无手动状态刷新；1000项、分组、禁选和布尔值保留。');
