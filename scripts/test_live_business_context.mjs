import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import ts from '../apps/web/node_modules/typescript/lib/typescript.js';
const code=ts.transpileModule(readFileSync('apps/web/src/replayContext.ts','utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText;
function context(search,hasWindow=true){const exports={};vm.runInNewContext(code,{exports,URLSearchParams,...(hasWindow?{window:{location:{search}}}:{})});return exports;}
const current=context('');assert.equal(current.liveMode,true);assert.equal(current.replayApiPath('/api/v1/simulation/commands'),'/api/v1/replay/live/workbench/commands');assert.equal(current.replayApiPath('/api/v1/auth/session'),'/api/v1/auth/session');assert.match(current.replayStorageKey('plan'),/continuous/);
for(const query of ['?data_mode=historical','?date=2025-11-29','?source=station%3Alanneng%3Asynthetic']){const c=context(query);assert.equal(c.liveMode,false);assert.equal(c.replayApiPath('/api/v1/simulation/context'),'/api/v1/simulation/context');}
const selected=context('?data_mode=live&date=2026-01-01');assert.equal(selected.liveMode,true);assert.equal(selected.replayApiPath('/api/v1/simulation/plans/a?x=1'),'/api/v1/replay/live/workbench/plans/a?x=1');
const replay=context('?data_mode=live&replay_session=owner');assert.equal(replay.liveMode,false);assert.equal(replay.replayApiPath('/api/v1/simulation/context'),'/api/v1/replay/sessions/owner/workbench/context');assert.equal(context('',false).liveMode,false);
console.log('通过：主入口、历史研究和单日模拟保持来源隔离；查询及写操作统一指向同一业务数据。');
