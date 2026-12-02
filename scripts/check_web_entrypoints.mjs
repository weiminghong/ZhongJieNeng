import {existsSync,readFileSync,readdirSync} from 'node:fs';
import path from 'node:path';
import ts from '../apps/web/node_modules/typescript/lib/typescript.js';
const root=path.resolve('apps/web/src'),seen=new Set();
function visit(file){
 if(seen.has(file)||!existsSync(file))return;
 seen.add(file);
 const ast=ts.createSourceFile(file,readFileSync(file,'utf8'),ts.ScriptTarget.Latest,true);
 function walk(node){
  const literal=(ts.isImportDeclaration(node)||ts.isExportDeclaration(node))?node.moduleSpecifier:ts.isCallExpression(node)&&node.expression.kind===ts.SyntaxKind.ImportKeyword?node.arguments[0]:undefined;
  if(literal&&ts.isStringLiteral(literal)&&literal.text.startsWith('.')){
   const base=path.resolve(path.dirname(file),literal.text);
   const target=[base,base+'.tsx',base+'.ts',path.join(base,'index.tsx'),path.join(base,'index.ts')].find(p=>existsSync(p)&&/\.tsx?$/.test(p));
   if(target)visit(target);
  }
  ts.forEachChild(node,walk);
 }
 walk(ast);
}
for(const name of ['main.tsx','settings-main.tsx','replay-main.tsx'])visit(path.join(root,name));
const unused=readdirSync(root).filter(f=>f.endsWith('.tsx')&&!seen.has(path.join(root,f)));
console.log(JSON.stringify({entries:['main.tsx','settings-main.tsx','replay-main.tsx'],reachable:seen.size,unused},null,2));
if(process.argv.includes('--strict')&&unused.length)process.exitCode=1;
