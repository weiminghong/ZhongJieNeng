import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync} from 'node:fs';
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
console.log('通过：账户、状态、选择区和异常信息不展示内部标识；业务数值及单位保留。');
