'use strict';
const $=id=>document.getElementById(id);
const labels={code:'代码回读',ready:'就绪',waiting:'等待复核',failed:'分支异常',completed:'已完成',rejected:'已驳回',
  done:'完成',expand:'展开分支',retry:'重试',insert:'插入',replace:'替换',remove:'移除',started:'新建',
  approve:'通过',reject:'驳回',publish:'发布',input:'商品清单',template:'模板',pending:'待执行',
  operator:'操作员',engine:'调度器',publisher:'发布者',reviewer:'复核员'};
const money=v=>v==null?'—':Array.isArray(v)?v.map(money).join(' + '):'¥'+(v/100).toFixed(2);
let current,catalog,busy=false,chosen;
const name=k=>catalog.registry[k]?.title||labels[k]||k.replace(/^item(\d+)$/,(_,n)=>'商品 '+(+n+1));
const role=()=>$('role').value;
function add(parent,tag,text='',cls=''){
  const el=document.createElement(tag);
  el.textContent=text;el.className=cls;parent.append(el);return el;
}
function button(parent,id,label,fn,cls=''){
  const el=add(parent,'button',label,cls);
  el.id=id;el.onclick=fn;return el;
}
async function api(method,args={}){
  const res=await fetch('/'+method,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(args)});
  const data=await res.json();
  if(!res.ok)throw Error(data.error||'请求失败');
  return data;
}
async function act(fn){
  if(busy)return;
  busy=true;$('alert').hidden=true;
  try{await fn()}
  catch(e){$('alert').textContent=e.message;$('alert').hidden=false}
  finally{busy=false;render()}
}
async function load(id){
  catalog=await api('list');
  const key=catalog.instances.find(i=>i.id===id)?.id||catalog.instances[0]?.id;
  if(key){current=await api('get',{key});localStorage.quote=key}
  chosen=null;
}
function change(op,after='',node='',play=false){
  return act(async()=>{
    chosen=null;
    do{
      current=await api('change',{key:current.id,revision:current.revision,actor:role(),op,after,node});
      render();
      if(!play||current.status!=='ready')break;
      await new Promise(resolve=>setTimeout(resolve,320));
    }while(true);
    catalog=await api('list');
  });
}
function draw(){
  const graph=$('graph'),s=current,r=catalog.registry;
  graph.replaceChildren();
  if(!s){add(graph,'h3','新建实例后，商品将按会员价或原价展开。');graph.style.padding='18px';return}
  graph.style.padding='0';
  const width=Math.max(350,s.amounts.length*168+10),height=251+s.route.length*84;
  const cx=width/2;
  Object.assign(graph.style,{width:width+'px',height:height+'px'});
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('width',width);svg.setAttribute('height',height);graph.append(svg);
  function wire(x,y,to,end){
    const path=document.createElementNS(svg.namespaceURI,'path'),mid=(y+end)/2;
    path.setAttribute('d','M '+x+' '+y+' V '+mid+' H '+to+' V '+end);
    path.setAttribute('stroke','#8aabbe');path.setAttribute('stroke-width','1.6');path.setAttribute('fill','none');
    svg.append(path);
  }
  function place(el,x,y){
    Object.assign(el.style,{left:x+'px',top:y+'px',transform:'translate(-50%,-50%)'});
  }
  function vertex(id,x,y,title,hint,value,state,small=false){
    const el=button(graph,'node-'+id,'',()=>{chosen={id};render()},'vertex '+state+(chosen?.id===id?' active':''));
    place(el,x,y);el.style.width=(small?157:224)+'px';el.style.height='54px';
    const label=add(el,'div');add(label,'b',title);add(label,'small',hint);add(el,'em',value);
  }
  vertex('input',cx,47,'商品清单','运行时展开',s.amounts.length+' 项',s.lines.length?'done':'');
  if(!s.lines.length){
    wire(cx,47,cx,223);
    vertex('items',cx,136,'按商品计价','动态模板','待展开','');
  }
  s.lines.forEach((line,i)=>{
    const x=(i+.5)*width/s.lines.length;
    wire(cx,47,x,136);wire(x,136,cx,223);
    vertex(line.id,x,136,name(line.id),line.kind==='member'?'会员九折':'原价',
      line.status==='failed'?'超时':money(line.result??line.amount),line.status,true);
  });
  s.route.forEach((id,i)=>{
    const y=223+i*84;
    const state=id==='review'&&['waiting','rejected'].includes(s.status)?s.status:
      s.results[id]?'done':'pending';
    vertex(id,cx,y,name(id),r[id].input+' → '+r[id].output,state==='done'?money(s.results[id].output):name(state),state);
    if(i===s.route.length-1)return;
    wire(cx,y,cx,y+84);
    if(s.status==='ready'&&role()==='operator'&&i+1>=s.cursor){
      const el=button(graph,'edge-'+id,'＋',()=>{chosen={edge:id};render()},'insert');
      el.title='在'+name(id)+'之后插入';place(el,cx,y+42);
    }
  });
}
function inspect(){
  const s=current,box=$('inspector'),r=catalog.registry;
  box.replaceChildren();
  if(!s)return;
  const id=chosen?.id,edge=chosen?.edge;
  if(edge){
    add(box,'h3','在「'+name(edge)+'」之后插入');
    const at=s.route.indexOf(edge)+1;
    const pos=kind=>s.route.findIndex(k=>r[k].kind===kind);
    for(const [k,b] of Object.entries(r)){
      const review=pos('approval');
      if(b.kind==='approval'&&Math.max(pos('discount'),pos('delivery'))>=at)continue;
      if(review!==-1&&at>review&&['discount','delivery'].includes(b.kind))continue;
      if(pos(b.kind)!==-1||b.kind==='discount'&&pos('delivery')!==-1&&pos('delivery')<at||
         b.kind==='delivery'&&pos('discount')>=at)continue;
      button(box,'add-'+k,name(k),()=>change('insert',edge,k));
    }
    if(box.childElementCount===1)add(box,'p','此位置暂无兼容积木');
    return;
  }
  if(!id){add(box,'h3','节点详情');add(box,'p','选择节点查看端口、执行结果与可用操作。');return}
  add(box,'h3',id==='items'?'动态分支':name(id));
  const line=s.lines.find(row=>row.id===id),out=s.results[id];
  if(line)add(box,'p',money(line.amount)+' → '+money(line.result)+' · 尝试 '+line.attempt+' 次');
  if(id==='input'||id==='items')add(box,'p',money(s.amounts));
  if(!r[id])return;
  add(box,'p',r[id].input+' → '+r[id].output);
  if(out)add(box,'p',money(out.inputs)+' → '+money(out.output));
  if(s.status==='ready'&&role()==='operator'&&s.route.indexOf(id)>=s.cursor&&!['sum','quote'].includes(id)){
    for(const k of Object.keys(r))if(k!==id&&r[k].kind===r[id].kind)
      button(box,'swap-'+k,'替换为'+name(k),()=>change('replace',id,k));
    button(box,'remove','移除此节点',()=>change('remove',id));
  }
}
function render(){
  if(!catalog)return;
  const {template,instances}=catalog,s=current,operator=role()==='operator';
  $('version').textContent='v'+template.version;$('template').textContent=template.route.map(name).join(' → ');
  $('runs').replaceChildren();
  for(const i of instances){
    const el=button($('runs'),'run-'+i.id,i.id.slice(0,8)+' · v'+i.version,()=>act(()=>load(i.id)),s?.id===i.id?'selected':'');
    add(el,'span',name(i.status));
  }
  $('step').disabled=$('play').disabled=busy||!operator||s?.status!=='ready';
  $('role').disabled=busy;$('start').disabled=busy||!operator;
  $('pythonOpen').disabled=busy||!s;
  $('publish').disabled=busy||role()!=='publisher'||s?.template!==template.version||String(s.route)===String(template.route);
  draw();inspect();
  if(!s)return;
  $('stamp').textContent=s.id.slice(0,8)+'  /  模板 v'+s.template+'  /  修订 '+s.revision;
  $('status').dataset.state=s.status;$('status').textContent=name(s.status);
  $('total').textContent=money(s.value);
  $('counter').textContent='已完成分支 '+s.lines.filter(x=>x.status==='done').length+' / '+s.amounts.length+'　流程 '+s.cursor+' / '+s.route.length;
  const box=$('actions');box.replaceChildren();
  if(s.status==='failed'){
    add(box,'span','分支超时，已保留其他商品的结果。');
    if(operator)button(box,'retry','仅重试失败分支',()=>change('retry'));
  }
  if(s.status==='waiting'){
    add(box,'span',role()==='reviewer'?'请核对商品明细和报价':'等待人工复核，请切换到复核员。');
    if(role()==='reviewer')for(const op of ['approve','reject'])button(box,op,name(op),()=>change(op));
  }
  $('events').replaceChildren();
  for(const e of [...s.events].reverse()){
    const a=add($('events'),'article',name(e.event)+' · '+name(e.node)+(e.block?' → '+name(e.block):'')+(e.output!=null?'　'+money(e.output):''));
    add(a,'small','r'+e.revision+' · '+name(e.actor)+' · '+new Date(e.utc).toLocaleTimeString());
  }
}
$('start').onclick=()=>act(async()=>{
  const amounts=$('amounts').value.split(/[,，]/).map(v=>{
    if(!/^\d+(\.\d{1,2})?$/.test(v.trim()))throw Error('请用逗号分隔金额，最多两位小数');
    return Math.round(Number(v)*100);
  });
  const item=await api('start',{amounts,member:Number($('member').value)-1,fault:$('fault').checked?0:-1});
  await load(item.id);
});
$('step').onclick=()=>change('step');
$('play').onclick=()=>change('step','','',true);
$('publish').onclick=()=>change('publish');
$('role').onchange=()=>{chosen=null;render()};
act(()=>load(localStorage.quote));

let imported,original;
function chain(box,steps){
  box.replaceChildren();
  for(const k of steps){
    if(box.childElementCount)add(box,'span','→');
    add(box,'b',name(k));
  }
}
function clearCode(){
  imported=null;$('pythonApply').hidden=true;$('pythonReview').replaceChildren();
}
$('pythonText').oninput=clearCode;
$('pythonOpen').onclick=()=>act(async()=>{
  original=await api('python',{key:current.id});
  if(original.revision!==current.revision)throw Error('请重新读取此实例');
  clearCode();
  chain($('pythonChain'),original.route);
  $('pythonText').value=original.code;
  $('pythonRead').disabled=$('pythonText').readOnly=current.status!=='ready'||role()!=='operator';
  $('pythonDialog').showModal();
});
$('pythonClose').onclick=()=>$('pythonDialog').close();
$('pythonDownload').onclick=()=>{
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([original.code],{type:'text/x-python;charset=utf-8'}));
  a.download='quote.py';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
};
$('pythonRead').onclick=()=>act(async()=>{
  clearCode();
  const code=$('pythonText').value;
  try{
    const args={key:current.id,revision:current.revision,code};
    const plan=await api('python/preview',args);
    if(code!==$('pythonText').value)return;
    chain($('pythonReview'),plan.route);
    if(String(plan.route)===String(plan.before))add($('pythonReview'),'small','图未变化');
    else{imported={...args,actor:role(),stamp:plan.stamp};$('pythonApply').hidden=false}
  }catch{ $('pythonReview').textContent='无法回读，请核对已登记步骤、执行位置和实例版本。' }
});
$('pythonApply').onclick=()=>act(async()=>{
  if(!imported||imported.code!==$('pythonText').value)return;
  try{
    current=await api('python/apply',imported);chosen=null;clearCode();$('pythonDialog').close();
  }catch{clearCode();$('pythonReview').textContent='版本已过期，请刷新后重新预览。'}
});
