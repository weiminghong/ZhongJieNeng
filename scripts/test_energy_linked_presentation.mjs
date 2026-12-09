import assert from 'node:assert/strict';
import fs from 'node:fs';
import {createRequire} from 'node:module';
const require = createRequire(import.meta.url);
const ts = require('../apps/web/node_modules/typescript');
const source = fs.readFileSync(new URL('../apps/web/src/energyLinkedPresentation.ts', import.meta.url), 'utf8');
const output = ts.transpileModule(source, {compilerOptions: {module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022}}).outputText;
const {linkedValues, weatherPoint, inputMethod, inputCategory} = await import('data:text/javascript;base64,' + Buffer.from(output).toString('base64'));
const point = {
  start: '2025-12-26T19:00:00+00:00', end: '2025-12-26T20:00:00+00:00', hour: '19:00', actual_visible: true,
  observation_values: {temperature_2m: 0, rt_lmp: -12, rt_minus_da_lmp: -4}, pv_comparison: 0,
  predictions: {pv_day: {value: 20}, pv_update: {value: 0, correction: -30}, price_day: {value: -8}, price_update: {value: -12, correction: -4}},
};
assert.equal(linkedValues(point, 'power').correction, -20, 'Adopted change must account for power clipping, not copy the raw residual');
assert.equal(linkedValues(point, 'power').actual, 0, 'Real zero is not missing');
assert.equal(linkedValues(point, 'price').actual, -12, 'Negative market prices remain valid');
assert.equal(linkedValues(point, 'spread').updated, -4, 'Spread remains distinct from price level');
assert.equal(linkedValues({...point, actual_visible: false}, 'price').actual, null, 'Unrevealed actuals must stay hidden');
const future = {...point, start: '2025-12-26T21:00:00+00:00', end: '2025-12-26T22:00:00+00:00', hour: '21:00', actual_visible: false, observation_values: {temperature_2m: 99}};
assert.equal(weatherPoint({points: [point, future], cutoff: '2025-12-26T20:00:00+00:00'}, future.start).hour, '19:00', 'Future selected hour must not reveal its future weather');
assert.equal(weatherPoint({points: [future], cutoff: '2025-12-26T20:00:00+00:00'}, future.start), undefined, 'No invented weather when none is available');
const reanalysis = {...point, observation_values: {temperature_2m: null}, values: {temperature_2m: 18}};
assert.equal(weatherPoint({mode: 'reconstruction', points: [reanalysis], cutoff: point.end}, point.start), reanalysis, 'Existing historical reanalysis must remain visible in the historical view');
assert.equal(weatherPoint({mode: 'strict', points: [reanalysis], cutoff: point.end}, point.start), undefined, 'Historical reanalysis does not become a verified as-of observation');
assert.equal(inputMethod({transform: {kind: 'rolling', stat: 'mean'}}), '窗口均值');
assert.equal(inputCategory({group: '气象', name: '短波辐射', transform: {kind: 'direct'}}), '天气');
assert.equal(inputCategory({group: '历史', name: '风电实际出力', transform: {kind: 'direct'}}), '历史');
console.log('12 linked-presentation semantic checks passed');
