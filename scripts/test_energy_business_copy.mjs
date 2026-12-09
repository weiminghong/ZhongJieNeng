import assert from 'node:assert/strict';
import {readFileSync,readdirSync,existsSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

if(process.platform!=='linux')throw new Error('请在已同步提交的服务器候选核验。');
const root=fileURLToPath(new URL('../',import.meta.url));
const source=path.join(root,'apps/web/src');
const forbidden=['研究资料已连接','公开市场研究原型','量价结果概览','保存预测与业务接续','当前保存范围','小时已保存'];
const failures=[];
function inspect(dir){
 for(const entry of readdirSync(dir,{withFileTypes:true})){
  const file=path.join(dir,entry.name);
  if(entry.isDirectory())inspect(file);
  else if(entry.name.endsWith('.tsx')){
   const text=readFileSync(file,'utf8');
   for(const phrase of forbidden)if(text.includes(phrase))failures.push(path.relative(root,file)+'：'+phrase);
  }
 }
}
inspect(source);
assert.deepEqual(failures,[],'业务前端仍含已明确删除的文案');
const workspace=readFileSync(path.join(source,'EnergyWorkspace.tsx'),'utf8');
assert.doesNotMatch(workspace,/energy-topbar-context|EnergyForecastSummary/);
assert.doesNotMatch(workspace,/account\.role_name/,'账户类型不占用顶栏');
assert.match(workspace,/catalog\.error/,'真实资料读取失败仍须展示');
assert.match(workspace,/EnergyTimeContext/,'全局业务时间仍须展示');
assert.equal(existsSync(path.join(source,'EnergyForecastSummary.tsx')),false,'重复任务摘要不得保留为备用组件');
const home=readFileSync(path.join(source,'EnergyLinkedHome.tsx'),'utf8');
assert.doesNotMatch(home,/business-home-heading|coverage\.count|selected\.slice\(11,16\)/);
assert.doesNotMatch(home,/历史观察说明|当前范围未显示风险提示/);
assert.match(home,/forecastErrorSummary/,'已接入的真实误差量化继续保留');
assert.doesNotMatch(home,/按当前已揭示实绩配对计算/,'数值字段不再附加计算说明');
assert.match(home,/EnergyDetail/);
assert.match(home,/ctx\.plans\.length>0/,'空方案不常驻辅助面板');
assert.doesNotMatch(readFileSync(path.join(source,'EnergyPeriodReport.tsx'),'utf8'),/business-report-preparation-grid|ctx\.coverage\.map/);
const sites=readFileSync(path.join(source,'EnergySites.tsx'),'utf8');
assert.doesNotMatch(sites,/profileOpen|setProfileOpen|showProfile|EnergyDialog|查看完整档案|收起电厂档案/,'禁止恢复完整档案窗体');
assert.match(sites,/energy-marker-card/,'地图图标的精简展示卡片不得误删');
assert.doesNotMatch(sites,/energy-site-aggregate|totalCapacity|regions=new Set/,'去掉重复汇总');
assert.match(sites,/search\.trim\(\)&&<section/,'空搜索不渲染重复列表');
assert.match(sites,/scrollWheelZoom:true/,'普通滚轮必须控制地图范围');
assert.doesNotMatch(sites,/server\.arcgisonline\.com|Esri|精确位置待核验|场站经营数据尚未关联|<footer/,'删除英文底图和常驻说明小字');
assert.match(sites,/tile\.openstreetmap\.fr\/hot/);
assert.match(sites,/电厂搜索结果/);
console.log('通过：全部前端组件不含已删除文案，日期、真实数值、单位与失败反馈保留。');

assert.doesNotMatch(sites,/<dt>交易市场|<dt>市场|\{site\.market\}/,'固定浙江业务不重复展示市场字段');
assert.doesNotMatch(sites,/sites\.length>1&&<label className="energy-site-name-search"/,'单电厂也必须保留用户要求的搜索');
assert.match(sites,/<label className="energy-site-name-search"/);

for(const filename of ['EnergySites.tsx','EnergySiteLiveMetrics.tsx','EnergyReplaySummary.tsx']){const contents=readFileSync(path.join(source,filename),'utf8');assert.doesNotMatch(contents,/CAISO|NP15|MET Norway|区域模拟|已揭示至|accessStatus|\\{site\\.data_status\\}/,'地图及共用摘要不恢复来源原名、模拟字样和静态待接入');if(filename!=='EnergyReplaySummary.tsx')assert.doesNotMatch(contents,/<time>/,'地图不重复展示时刻');}
