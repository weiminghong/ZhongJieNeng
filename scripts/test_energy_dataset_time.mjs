import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import ts from '../apps/web/node_modules/typescript/lib/typescript.js';

const source=readFileSync(new URL('../apps/web/src/energyNavigation.ts',import.meta.url),'utf8');
const code=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.ESNext,target:ts.ScriptTarget.ES2022}}).outputText;
const {datasetDayEnd,readEnergyNavigation,energyURL}=await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'));
const retired='?source=market%3Ashandong&tab=raw&task=pv_day_ahead_reference&date=2025-11-29';
const entry=readEnergyNavigation(retired);
assert.deepEqual([entry.page,entry.source,entry.day,entry.problem],['data','','','']);
assert.equal(readEnergyNavigation(retired.replace('tab=raw','tab=plan')).page,'plan');
for(const extra of ['record=old','plan=saved','bundle=old','review=old','replay_session=past','source=source_other','page=plan']){
 const pinned=readEnergyNavigation(retired+'&'+extra);
 assert.equal(pinned.legacyPage,undefined);
 assert.ok(pinned.problem);
}
const current=readEnergyNavigation('?page=plan&source=source_example&day=2025-12-30&plan=saved_plan');
assert.deepEqual([current.source,current.day,current.plan,current.problem],['source_example','2025-12-30','saved_plan','']);
assert.equal(datasetDayEnd('2025-12-31'),'2026-01-01T00:00:00');
assert.equal(datasetDayEnd('2024-02-29'),'2024-03-01T00:00:00');
assert.equal(datasetDayEnd('2025-03-09'),'2025-03-10T00:00:00');
assert.equal(datasetDayEnd('2025-11-02'),'2025-11-03T00:00:00');
assert.equal(datasetDayEnd('2025-02-29'),'');
const nav=readEnergyNavigation('?page=day&day=2025-12-31&task=price_day&hour=21&mode=strict&cutoff=2026-01-01T04:00:00Z');
assert.equal(nav.day,'2025-12-31');assert.equal(nav.hour,'21');
assert.equal(nav.mode,'reconstruction');assert.equal(nav.cutoff,'2026-01-01T00:00:00');assert.equal(nav.problem,'');
assert.equal(readEnergyNavigation('?day=2025-12-31&mode=obsolete&cutoff=invalid').problem,'');
const fixed=readEnergyNavigation('?day=2025-12-31&plan=saved_plan&bundle=saved_bundle&review=saved_review&mode=strict');
assert.equal(fixed.plan,'saved_plan');assert.equal(fixed.bundle,'saved_bundle');assert.equal(fixed.review,'saved_review');
const url=new URL(energyURL({page:'day',source:'source_example',day:nav.day,cutoff:nav.cutoff,mode:'strict',module:'price_day',selected:'2025-12-31T21:00:00+00:00',plan:'',bundle:'',analysis:'curves'}),'http://example.invalid');
assert.equal(url.searchParams.get('day'),'2025-12-31');assert.equal(url.searchParams.get('hour'),'21');
assert.equal(url.searchParams.has('mode'),false);assert.equal(url.searchParams.has('cutoff'),false);
const page=readFileSync(new URL('../apps/web/src/EnergyWorkspace.tsx',import.meta.url),'utf8');
assert.doesNotMatch(page,/当前资料和时间口径|energy-mode-choices|energy-scope-help|研究观察截至|dialog==='scope'/);
assert.match(page,/setMode\(fixed.mode\)/);assert.match(page,/setMode\(p.mode\)/);
console.log('通过：数据集原生日期/跨年/闰日/夏令时日期；旧模式与截止参数不再改变浏览；保存对象引用保留；界面入口已移除。');
