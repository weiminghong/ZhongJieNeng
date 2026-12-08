import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';

if(process.platform!=='linux')throw Error('请在已同步提交的服务器候选核验界面文案。');
const root=fileURLToPath(new URL('../',import.meta.url)),require=createRequire(import.meta.url);
const ts=require(path.join(process.env.CECEP_WEB_NODE_MODULES||path.join(root,'apps/web/node_modules'),'typescript'));
const src=path.join(root,'apps/web/src'),seen=new Set(),copy=new Map();
const digest=value=>crypto.createHash('sha256').update(value).digest('hex').slice(0,20);
const normalize=value=>value.replace(/\s+/g,' ').trim();
const editorial=/(仅供|仅作|不代表|不构成|不会|不自动|先看|点击|此处|这里|保留原|配对|口径|说明|[。；])/;
const relative=file=>path.relative(root,file).replaceAll(path.sep,'/');
function resolve(from,specifier){
 if(!specifier.startsWith('.'))return null;
 const base=path.resolve(path.dirname(from),specifier);
 for(const file of [base,...['.tsx','.ts','.jsx','.js','/index.tsx','/index.ts'].map(ext=>base+ext)]){
  if(/\.[tj]sx?$/.test(file)&&fs.existsSync(file)&&fs.statSync(file).isFile())return file;
 }
 return null;
}
function record(file,node,kind,tree){
 const text=normalize(node.getText(tree)),key=digest(relative(file)+'\n'+kind+'\n'+text);
 const prior=copy.get(key),line=tree.getLineAndCharacterOfPosition(node.getStart(tree)).line+1;
 if(prior){prior.occurrences++;prior.lines.push(line);return;}
 copy.set(key,{key,file:relative(file),kind,occurrences:1,lines:[line],text});
}
function visitFile(file){
 if(seen.has(file))return;seen.add(file);
 const tree=ts.createSourceFile(file,fs.readFileSync(file,'utf8'),ts.ScriptTarget.Latest,true,file.endsWith('x')?ts.ScriptKind.TSX:ts.ScriptKind.TS);
 function walk(node){
  if((ts.isImportDeclaration(node)||ts.isExportDeclaration(node))&&node.moduleSpecifier&&ts.isStringLiteral(node.moduleSpecifier)){
   if(!node.isTypeOnly&&!node.importClause?.isTypeOnly){const target=resolve(file,node.moduleSpecifier.text);if(target)visitFile(target);}
  }
  if(ts.isCallExpression(node)&&node.expression.kind===ts.SyntaxKind.ImportKeyword&&node.arguments[0]&&ts.isStringLiteral(node.arguments[0])){
   const target=resolve(file,node.arguments[0].text);if(target)visitFile(target);
  }
  if(ts.isJsxElement(node)&&['p','small'].includes(node.openingElement.tagName.getText(tree)))record(file,node,node.openingElement.tagName.getText(tree),tree);
  if(ts.isJsxElement(node)&&!['p','small'].includes(node.openingElement.tagName.getText(tree))){
   const klass=node.openingElement.attributes.properties.find(p=>ts.isJsxAttribute(p)&&p.name.getText(tree)==='className');
   if(klass&&/(note|explanation|caption|notice|purpose|help|muted)/.test(klass.initializer?.getText(tree)||''))record(file,node,'annotation',tree);
  }
  if(ts.isJsxAttribute(node)&&['description','subtitle'].includes(node.name.getText(tree))&&node.initializer)record(file,node,'description',tree);
  if(ts.isJsxText(node)||ts.isStringLiteral(node)||ts.isNoSubstitutionTemplateLiteral(node)||ts.isTemplateExpression(node)){
   const value=ts.isTemplateExpression(node)?node.head.text+node.templateSpans.map(s=>s.literal.text).join(''):node.text;
   if(/[\u3400-\u9fff]/.test(value)&&(value.length>=24||editorial.test(value))){
    let parent=node.parent,insideCopy=false;
    while(parent){
     if(ts.isJsxElement(parent)&&['p','small'].includes(parent.openingElement.tagName.getText(tree))){insideCopy=true;break;}
     if(ts.isJsxAttribute(parent)&&['description','subtitle'].includes(parent.name.getText(tree))){insideCopy=true;break;}
     parent=parent.parent;
    }
    if(!insideCopy)record(file,node,ts.isJsxText(node)?'visible_sentence':'sentence',tree);
   }
  }
  ts.forEachChild(node,walk);
 }
 walk(tree);
}
visitFile(path.join(src,'App.tsx'));
const entries=[...copy.values()].sort((a,b)=>a.file.localeCompare(b.file)||a.lines[0]-b.lines[0]);
const contractPath=path.join(root,'harness/frontend-copy-contract.json');
const report={protocol:'frontend_copy_v1',files:[...seen].map(relative).sort(),entries,issues:[]};
if(!process.argv.includes('--inventory')){
 if(!fs.existsSync(contractPath))throw Error('缺少逐项审阅的前端文案合同。');
 const contract=JSON.parse(fs.readFileSync(contractPath,'utf8')),allowed=new Map(contract.entries.map(entry=>[entry.key,entry]));
 for(const entry of entries){
  const approval=allowed.get(entry.key);
  if(!approval||approval.file!==entry.file||!approval.reviewedPurpose||!['value','content','state','confirmation','accessibility','internal'].includes(approval.category)||approval.category==='internal'&&entry.kind!=='sentence'||entry.occurrences>approval.occurrences)report.issues.push({file:entry.file,lines:entry.lines,key:entry.key,text:entry.text.slice(0,220),reason:'新增或重复文案未按业务用途审阅'});
 }
 const banned=/(按当前显示版本与已揭示实绩配对|历史统计用于事后研究|正值为高估，负值为低估|不代表正式经营收益|不会自动|不自动提交市场|仅供回看|不作为当前|这里比较|此处比较)/;
 for(const entry of entries)if(banned.test(entry.text)&&allowed.get(entry.key)?.category!=='internal')report.issues.push({file:entry.file,lines:entry.lines,key:entry.key,reason:'常驻实现说明或边界解释未删除'});
 const stale=contract.entries.filter(entry=>!copy.has(entry.key));
 if(stale.length)report.issues.push({reason:'文案合同包含已失效的审阅项',keys:stale.map(entry=>entry.key)});
}
const out=path.join(root,'runtime/frontend-copy-review.json');fs.mkdirSync(path.dirname(out),{recursive:true});fs.writeFileSync(out,JSON.stringify(report,null,2));
console.log(JSON.stringify({files:report.files.length,paragraphs:entries.length,issues:report.issues,report:out}));
if(report.issues.length)process.exitCode=1;
