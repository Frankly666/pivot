// Run at the repository root after installing the frontend dependencies.
// Source inventory only. Runtime coverage must be reported independently.
const fs = require('node:fs')
const path = require('node:path')
const {parse} = require('node:module').createRequire(path.resolve('frontend/package.json'))('@babel/parser')
const read = f => fs.readFileSync(f, 'utf8')
const root = 'frontend/src/'
const aliases = Object.fromEntries([...read('frontend/vite.config.ts').matchAll(/'(@[^']*)': path.resolve\(__dirname, 'src\/([^']+)'\)/g)].map(m=>[m[1],m[2]]))
const files = fs.readdirSync(root, {recursive:true}).filter(f=>/\.tsx?$/.test(f) && !f.endsWith('.d.ts')).sort()
const compiled = new Set(files)
const queue = new Set(files.filter(f=>!f.startsWith('vendor/')))
const reports = {
  controls:[['source','line','element','name or binding','events','state attributes']],
  icons:[['source','line','element','size','label']],
  shortcuts:[['source','line','keyboard or pointer event']],
  states:[['source','line','state references']],
  modules:[['source','jsx functions','controls','imported styles']],
  transport:[['source','line','API or event']],
  styles:[['source','lines','breakpoints','animations']],
  tests:[['source','line','suite or case']],
}
function scrub(str) {
  return String(str??'').replace(/https?:\/\/\S+|\b\d+\.\d+\.\d+\.\d+\b|\S+\.(com|cn|net)\b|[A-Za-z0-9_-]{40,}/g,'[…]')
    .replace(/[\s\t]+/g,' ').trim().replace(/^[=+\-@]/,v=>"'"+v).slice(0,160)
}
function resolve(file,target){
  if(!target)return
  const base=target.startsWith('.')?path.normalize(path.join(path.dirname(file),target)):aliases[target]??(target.startsWith('@/')?aliases['@']+target.slice(1):null)
  if(!base)return
  const found=['','.tsx','.ts','/index.tsx','/index.ts'].map(ext=>base+ext).find(f=>compiled.has(f))
  if(found)queue.add(found)
}
function visit(n,cb,parent){
  if(!n || !n.type)return
  cb(n,parent)
  for(const [key,v] of Object.entries(n)){
    if(['loc','leadingComments','trailingComments','innerComments','extra'].includes(key))continue
    if(Array.isArray(v))v.forEach(child=>visit(child,cb,n))
    else if(v?.type)visit(v,cb,n)
  }
}
const states=/\b(loading|busy|pending|paused|offline|online|connected|active|waiting|working|blocked|rejected|fail(?:ed|ure)?|error|ready|retry|resyncing|disabled|expired|revoked|cancelled|success|done|empty|open|stale|initialSnapshot|no_results|saving|saved|disconnected|unauthorized|unavailable|unconfigured|invalid|unverified|locked|progress|queued|closed|running|timeout|denied)\b/gi
for(const f of queue){
  const code=read(root+f), names=new Set(), styles=[], icons=new Set(), before=reports.controls.length
  let tree
  try { tree=parse(code,{sourceType:'module',plugins:['typescript',...(f.endsWith('x')?['jsx']:[]),'decorators-legacy']}) }
  catch(error) {console.error(f,error.message); process.exitCode=1;continue}
  const source=n=>n?code.slice(n.start,n.end):''
  const display=n=>n?.type==='StringLiteral'?n.value:source(n)
  visit(tree.program,(n,parent)=>{
    const loc=[f,n.loc.start.line]
    if(['ImportDeclaration','ExportAllDeclaration','ExportNamedDeclaration'].includes(n.type)&&n.importKind!=='type'&&n.exportKind!=='type'){
      const target=n.source?.value
      resolve(f,target)
      if(target?.endsWith('.css'))styles.push(target)
      if(/lucide|[Ii]cons?/.test(target))n.specifiers.forEach(s=>icons.add(s.local.name))
    }
    if(n.type==='CallExpression'&&n.callee?.type==='Import')resolve(f,n.arguments[0]?.value)
    if(n.type==='ImportExpression')resolve(f,n.source?.value)
    if(/^(FunctionDeclaration|VariableDeclarator)$/.test(n.type)&&/^[A-Z]/.test(n.id?.name)&&f.endsWith('.tsx'))names.add(n.id.name)
    if(n.type!=='JSXOpeningElement')return
    const tag=source(n.name),attrs={}
    for(const a of n.attributes)if(a.type==='JSXAttribute')attrs[source(a.name)]=a.value?display(a.value):'true'
    const keys=Object.keys(attrs)
    const label=attrs['aria-label']||attrs.title||attrs.label||attrs.placeholder||attrs['aria-labelledby']||parent.children?.filter(x=>['JSXText','JSXExpressionContainer'].includes(x.type)).map(source).join(' ').trim()||attrs.className
    const handlers=keys.filter(k=>/^on[A-Z]/.test(k))
    const state=keys.filter(k=>/^(disabled|readOnly|role|tabIndex|checked|required|type|aria-(expanded|disabled|selected|checked|pressed|current|busy|live))$/.test(k)).map(k=>k+'='+attrs[k])
    if(icons.has(tag)||/^(svg|Icon)$|Icon$/.test(tag))reports.icons.push([...loc,tag,attrs.size||attrs.width,attrs['aria-label']||attrs.title])
    if(/^(a|input|button|select|option|textarea|form|label|details|summary|dialog|iframe|video|audio)$|Button|Picker|Dropdown|MenuItem|Toggle|Switch|Checkbox|Slider|Combobox|TabTrigger|ActionIcon|Link$/.test(tag)||handlers.length||keys.some(k=>['href','tabIndex','contentEditable','draggable'].includes(k))||/button|link|option|tab|switch|menuitem|checkbox|radio|textbox|combobox/.test(attrs.role||''))reports.controls.push([...loc,tag,label,handlers.join(' '),state.join(' ')])
  })
  reports.modules.push([f,[...names].join(' '),reports.controls.length-before,styles.join(' ')])
  code.split('\n').forEach((line,i)=>{
    if(/^\s*(?:\/\/|\*|\/\*)/.test(line))return
    if(/\.key\b|\.(?:ctrl|meta|shift|alt)Key\b|onKey(?:Down|Up)|on(?:Pointer|Touch|Drag|Drop)|addEventListener\(['"](?:key|touch|pointer)/.test(line))reports.shortcuts.push([f,i+1,line])
    const state=line.match(states)
    if(state)reports.states.push([f,i+1,[...new Set(state)].join(' ')])
    if(!f.startsWith('vendor/')&&/\/user\/|\/api\/v1|new (EventSource|WebSocket)|addEventListener\(['"](message|error|open|snapshot|turn|task)/.test(line))reports.transport.push([f,i+1,line])
  })
}
for(const f of fs.readdirSync(root,{recursive:true}).filter(f=>f.endsWith('.css')&&!f.startsWith('vendor/')).sort()){
 const css=read(root+f)
 reports.styles.push([f,css.split('\n').length,[...new Set(css.match(/(?:max|min)-width:\s*\d+px(?=\))/g))].join(' '),(css.match(/@keyframes/g)||[]).length])
}
for(const f of fs.readdirSync('frontend/tests',{recursive:true}).filter(x=>/\.tsx?$/.test(x)).sort()){
 read('frontend/tests/'+f).split('\n').forEach((s,i)=>{if(/^\s*(?:describe|it|test)(?:\.|\()/.test(s))reports.tests.push([f,i+1,s])})
}
for(const [name,rows] of Object.entries(reports)){
 fs.writeFileSync(path.join(__dirname,name+'.tsv'),rows.map(row=>row.map(scrub).join('\t')).join('\n')+'\n')
 console.log(name,rows.length-1)
}
