"""Build and inspect the report preview on a synchronized Linux server checkout."""
import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from unittest.mock import patch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--node', required=True)
    parser.add_argument('--modules', required=True)
    parser.add_argument('--playwright', required=True)
    parser.add_argument('--browsers', required=True)
    args = parser.parse_args()
    if platform.system() != 'Linux':
        raise SystemExit('Run this preview on the synchronized server checkout.')
    root = Path(__file__).resolve().parents[1]
    output = root / 'runtime/review-report-layout'
    output.mkdir(parents=True, exist_ok=True)
    if not output.resolve().is_relative_to((root / 'runtime').resolve()):
        raise SystemExit('Preview output must remain in the checkout runtime directory.')
    for name in ('tmp', 'cache'):
        (output / name).mkdir(exist_ok=True)
    os.environ.update(TMPDIR=str(output / 'tmp'), XDG_CACHE_HOME=str(output / 'cache'),
                      PLAYWRIGHT_BROWSERS_PATH=args.browsers,
                      CECEP_DB_PATH=str(output / 'unused-auth.sqlite3'),
                      CECEP_LLM_SETTINGS_PATH=str(output / 'unused-provider.json'),
                      CECEP_LLM_API_KEY='', CECEP_KNOWLEDGE_ACCESS_JSON='')
    sys.path[:0] = [str(root / 'src'), str(root)]
    from tests.test_energy_workflow import EnergyFlow
    from cecep_console import energy_period_report as reports
    from cecep_console.energy_store import opened
    from cecep_console.energy_workflow import mutate
    from cecep_console.knowledge_core import Access

    class PreviewFlow(EnergyFlow):
        def write_csv(self, name, headers, rows):
            if name == 'source.csv':
                rows[1][1] = '0'
                rows[2][2:5] = ['-3', '-1', '2']
            elif name == 'pred.csv':
                rows[2][4], rows[2][6] = '-2', '0'
            return super().write_csv(name, headers, rows)

    fixture = PreviewFlow(methodName='runTest')
    fixture.setUp()
    try:
        reports.initialize(fixture.db)
        original = fixture.plan()
        starts = fixture.details(original)['points']
        revised = mutate(fixture.db, 'revise', original, {**fixture.body,
            'changes': [{'start': starts[7]['start'], 'pv': 30}],
            'reason': '软件演示：认为出力参考偏低，上调研究参考后等待实绩检验。'},
            fixture.actor, 'preview-revision-one')['plan_id']
        adopted = mutate(fixture.db, 'revise', revised, {**fixture.body,
            'changes': [{'start': starts[8]['start'], 'pv': 28, 'price': 20}],
            'reason': '软件演示：修订量价研究参考，核对后续实绩。'},
            fixture.actor, 'preview-revision-two')['plan_id']
        mutate(fixture.db, 'archive', adopted, {**fixture.body, 'confirmed': True,
            'reason': '软件演示：固定研究版本，未作为真实申报或执行回执。'},
            fixture.actor, 'preview-plan-archive')
        body = {'source_id': fixture.sid, 'period': 'day', 'date': '2025-01-01',
                'observed_until': '2025-01-02T00:00:00Z', 'mode': 'reconstruction'}
        access = Access(principal=fixture.actor)
        job = reports.enqueue(fixture.db, body, fixture.actor, 'preview-report-generate', access)
        analysis = {'status': 'not_configured', 'mode': 'deterministic_tools_only',
                    'summary': '软件测试工具汇总', 'recommendations': [], 'risks': [], 'counterview': []}
        with patch('cecep_console.energy_runtime.task_access', return_value=access), \
                patch('cecep_console.energy_guidance.analyze', return_value=analysis):
            if not reports.run_one(fixture.db):
                raise RuntimeError('Preview report was not processed.')
        with opened(fixture.db) as connection:
            result = connection.execute('SELECT state,result_id,error FROM energy_period_report_job WHERE id=?', (job['job_id'],)).fetchone()
            if result['state'] != 'succeeded':
                raise RuntimeError('Isolated report generation did not succeed.')
            report = reports.detail(connection, result['result_id'])
            report['evidence'] = reports.report_evidence(connection, report)
        report.pop('actor', None)
        report.update(operator_name='隔离测试', can_confirm=False)
        (output / 'fixture.json').write_text(json.dumps(report, ensure_ascii=False), encoding='utf-8')
    finally:
        fixture.tearDown()

    relative = os.path.relpath(root / 'apps/web/src', output).replace(os.sep, '/')
    entry = r'''
import {createRoot} from 'react-dom/client';
import {Sun,ClipboardCheck,Database,ChartNoAxesCombined,FilePenLine} from 'lucide-react';
import {PeriodReportReader,PeriodReportToolbar,type PeriodReportData} from '__SOURCE__/EnergyPeriodReport';
import reportData from './fixture.json';
import '__SOURCE__/styles/tokens.css';
import '__SOURCE__/styles/app.css';
import '__SOURCE__/styles/energy.css';
import '__SOURCE__/styles/energy-layout.css';
import '__SOURCE__/styles/energy-period-report.css';
const report=reportData as PeriodReportData;
createRoot(document.getElementById('root')!).render(<div className="energy-app"><aside className="energy-navigation"><div className="energy-brand"><Sun size={28}/><div><strong>中节能</strong><span>光伏量价工作台</span></div></div><nav>{[{name:'核心预测',icon:ChartNoAxesCombined},{name:'运行数据',icon:Database},{name:'量价方案',icon:FilePenLine},{name:'复盘与经验',icon:ClipboardCheck}].map(item=><span className="preview-nav" key={item.name} aria-current={item.name==='复盘与经验'?'page':undefined}><item.icon size={18}/>{item.name}</span>)}</nav></aside><main className="energy-main"><header className="energy-topbar"><span>复盘与经验</span><span className="preview-disclosure">交互预览 · 软件测试数据</span></header><div className="energy-content"><section className="energy-period-report"><PeriodReportToolbar report={report} period="day" observed={report.observed_until}/><PeriodReportReader report={report}><footer className="epr-review-footer"><div><strong>待人工复核</strong><span>覆盖 {report.body.covered_hours}/{report.body.expected_hours} 小时 · 待登记处置 {report.body.pending_risks} 项</span></div><button type="button" className="primary-button" disabled>复核归档</button></footer></PeriodReportReader></section></div></main></div>);
'''.replace('__SOURCE__', relative)
    (output / 'entry.tsx').write_text(entry, encoding='utf-8')
    config = {'root': str(root), 'output': str(output), 'modules': args.modules,
              'playwright': args.playwright}
    (output / 'config.json').write_text(json.dumps(config), encoding='utf-8')
    builder = r'''
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const config=JSON.parse(fs.readFileSync(path.join(__dirname,'config.json'),'utf8'));
const esbuild=require(path.join(config.modules,'esbuild'));
(async()=>{
 const bundled=esbuild.buildSync({entryPoints:[path.join(config.output,'entry.tsx')],outfile:path.join(config.output,'bundle.js'),bundle:true,minify:true,jsx:'automatic',platform:'browser',nodePaths:[config.modules],define:{'process.env.NODE_ENV':'"production"'},write:false,logLevel:'warning'});
 const js=bundled.outputFiles.find(f=>f.path.endsWith('.js')).text,css=bundled.outputFiles.find(f=>f.path.endsWith('.css')).text;
 const html='<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="source_mode" content="synthetic"><title>复盘报告布局预览</title><style>'+css+'</style><style>.preview-nav{display:flex;gap:12px;align-items:center;padding:12px 14px;font-size:14px;opacity:.75;border-radius:5px}.preview-nav[aria-current=page]{background:var(--ce-color-primary);opacity:1}.preview-disclosure{margin-left:auto;font-size:12px;color:var(--ce-color-warning)}@media(max-width:760px){.energy-navigation{display:none}.energy-app{display:block}.energy-content{padding:12px}.energy-topbar{padding-inline:16px}}</style></head><body><div id="root"></div><script>'+js.replace(new RegExp('<'+'/script','gi'),'<'+String.fromCharCode(92)+'/script')+'</script></body></html>';
 fs.writeFileSync(path.join(config.output,'preview.html'),html);
 const {chromium}=require(config.playwright),browser=await chromium.launch({headless:true});
 const checks=[],errors=[],sizes=[];
 try{
  const page=await browser.newPage({viewport:{width:1440,height:810}});page.on('pageerror',e=>errors.push(e.message));await page.setContent(html);await page.getByRole('heading',{name:'本期经验总结',exact:true}).waitFor();
  const geometry=await page.evaluate(()=>{const box=s=>document.querySelector(s).getBoundingClientRect().toJSON();return {report:box('.energy-period-report'),toolbar:box('.epr-toolbar'),tabs:box('.epr-chapter-tabs'),panel:box('.epr-chapter-panel:not([hidden])'),pager:box('.epr-chapter-pagination'),archive:box('.epr-review-footer button')}});
  assert.ok(geometry.toolbar.height<=52,'Desktop toolbar wrapped into too many rows');assert.ok(geometry.tabs.bottom-geometry.report.top<115,'Header remains too tall');assert.ok(geometry.pager.top>=geometry.panel.bottom,'Pagination must follow the content');assert.ok(geometry.archive.right<geometry.pager.left,'Archive and pagination must be separate');assert.ok(Math.abs(geometry.pager.right-(geometry.report.right-21))<4,'Pagination must align with the bottom right');
  checks.push('1440×810顶部仅一行工具栏与页签；翻页位于正文之后右侧，归档独立在左侧');
  await page.getByRole('navigation',{name:'报告章节翻页'}).getByRole('button',{name:'下一页',exact:true}).click();assert.equal(await page.getByRole('tab',{name:/经验与改进/}).getAttribute('aria-selected'),'true');await page.getByRole('tab',{name:/经验摘要/}).click();await page.locator('.epr-experience-list article').first().getByRole('button',{name:'查看依据',exact:true}).click();assert.equal(await page.getByRole('dialog').count(),0);assert.match(await page.locator('.epr-case-heading').innerText(),/07:00/);await page.getByRole('button',{name:'查看这个时段的数值依据',exact:true}).click();const values=await page.getByRole('table',{name:'逐时偏差明细'}).locator('tbody tr').first().locator('th,td').allTextContents();assert.equal(values[1],'25');assert.equal(values[2],'30');assert.equal(values[3],'27');checks.push('章节翻页、对应调整依据与同点采用值联动保持有效');
  for(const [width,height] of [[1280,720],[1440,810],[1720,720],[1920,1080],[768,1024],[375,812],[320,740]]){await page.setViewportSize({width,height});for(const name of ['经验摘要','经验与改进','风险处置','数值依据']){await page.getByRole('tab',{name:new RegExp(name)}).click();const overflow=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth,nested:[...document.querySelectorAll('.energy-period-report *')].filter(e=>{const s=getComputedStyle(e);return ['auto','scroll'].includes(s.overflowY)&&e.scrollHeight>e.clientHeight+1}).length}));assert.ok(overflow.scroll<=overflow.width,JSON.stringify(overflow));assert.equal(overflow.nested,0)}sizes.push(`${width}x${height}`)}checks.push('四章在七种尺寸无横向溢出和内部纵向滚动');
  await page.setViewportSize({width:1440,height:810});await page.getByRole('tab',{name:/经验摘要/}).click();await page.evaluate(()=>{document.activeElement?.blur();scrollTo(0,0)});await page.screenshot({path:path.join(config.output,'preview-desktop.png'),fullPage:false});await page.screenshot({path:path.join(config.output,'preview-full.png'),fullPage:true});await page.getByRole('tab',{name:/经验与改进/}).click();await page.evaluate(()=>scrollTo(0,0));await page.screenshot({path:path.join(config.output,'preview-experiences.png'),fullPage:false});await page.setViewportSize({width:375,height:812});await page.getByRole('tab',{name:/经验摘要/}).click();await page.evaluate(()=>scrollTo(0,0));await page.screenshot({path:path.join(config.output,'preview-mobile.png'),fullPage:false});assert.deepEqual(errors,[]);
  fs.writeFileSync(path.join(config.output,'receipt.json'),JSON.stringify({source_mode:'synthetic',production:false,scope:'服务器隔离预览：紧凑报告工具栏、模块化经验内容、右下翻页',checks,errors,sizes,geometry,files:['preview.html','preview-desktop.png','preview-full.png','preview-experiences.png','preview-mobile.png']},null,2));
  console.log(JSON.stringify({checks,output:config.output}));
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
'''
    (output / 'render.cjs').write_text(builder, encoding='utf-8')
    subprocess.run([args.node, str(output / 'render.cjs')], check=True, cwd=root)


if __name__ == '__main__':
    main()
