const assert=require('node:assert/strict'),path=require('node:path'),Module=require('node:module'),esbuild=require('../apps/web/node_modules/esbuild');
const file=path.resolve('apps/web/src/RevisionEvaluation.tsx');const built=esbuild.buildSync({stdin:{contents:"import React from 'react';import {renderToStaticMarkup} from 'react-dom/server';import View from './RevisionEvaluation';export const render=value=>renderToStaticMarkup(<View value={value} unit='MW'/>);",resolveDir:path.dirname(file),loader:'tsx'},bundle:true,write:false,loader:{'.css':'empty'},platform:'node',format:'cjs',logLevel:'silent'});const m=new Module(file,module);m.filename=file;m.paths=Module._nodeModulePaths(path.dirname(file));m._compile(built.outputFiles[0].text,file);const {render}=m.exports;
const base={fresh:{points:1,paired:0,mae:null,comparison_points:0,baseline_mae:null},baseline:{points:95,paired:44,mae:600},adopted:{}};
assert.match(render(base),/待实绩/);assert.doesNotMatch(render(base),/新预测平均绝对误差<\/dt><dd>600/);
assert.match(render({...base,fresh:{...base.fresh,points:0}}),/未产生新预测/);assert.doesNotMatch(render({...base,fresh:{...base.fresh,points:0}}),/待实绩/);
assert.match(render({...base,unclassified:24}),/暂不能拆分/);assert.doesNotMatch(render({...base,unclassified:24}),/待实绩/);
assert.match(render({...base,fresh:{...base.fresh,paired:1,mae:0,comparison_points:1,baseline_mae:4}}),/0\.00 MW/);
console.log('通过：新预测待实绩、未产生新点、旧记录未分类、真实零误差分别表达，基线误差不冒充新预测误差。');
