'use strict';
const $=id=>document.getElementById(id);
const labels={draft:'编辑草案',ready:'就绪',paused:'分支异常',completed:'已完成',history:'历史回放',
  sum:'子图求和',double:'乘以二',finish:'加一',pending:'待处理',done:'完成',retry:'重试',failed:'失败'};
const initial=()=>[1,[2,3],4];
const num=x=>x.split('.').slice(1).map(Number);
const lookup=(d,id)=>num(id).reduce((v,i)=>v[i],d);
const parent=id=>id.slice(0,id.lastIndexOf('.'));
const order=id=>Number(id.split('.').at(-1));
let data=initial(),selected='0',folds=new Set(),undo=[],fault='',live,view,draft,instances=[],drag,busy=false;
function add(box,tag,title='',cls=''){
  const el=document.createElement(tag);el.textContent=title;el.className=cls;box.append(el);return el;
}
function action(box,id,text,cb,cls=''){
  const el=add(box,'button',text,cls);el.id=id;
  el.onclick=()=>run(cb);return el;
}
async function api(route,args={}){
  const res=await fetch('/tree/'+route,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(args)});
  if(!res.ok)throw Error('无法保存。检查分组非空、深度不超过 5、每组最多 12 项、全图最多 128 个节点，或刷新实例版本。');
  return res.json();
}
async function run(fn){
  if(busy)return;
  busy=true;$('notice').hidden=true;
  try{await fn()}
  catch(e){$('notice').hidden=false;$('notice').textContent=e.message}
  finally{busy=false;if(draft||view)render()}
}
function inputOf(plan,k='0'){
  const n=plan.steps[k];
  if(n.kind==='sum')return n.children.map(c=>inputOf(plan,c));
  return {kind:n.kind,value:n.value};
}
function storeDraft(){
  localStorage.treeDraft=JSON.stringify({data,fault});
  localStorage.removeItem('treeInstance');
}
async function edit(fn){
  const next=structuredClone(data),focus=fn(next);
  const checked=await api('preview',{data:next});
  undo.push({data,fault,draft});if(undo.length>50)undo.shift();
  data=next;draft=checked;selected=focus||'0';fault='';folds.clear();storeDraft();
}
async function openDraft(next){
  const checked=await api('preview',{data:next});
  draft=checked;data=next;view=live=null;selected='0';folds.clear();undo=[];fault='';storeDraft();
}
async function show(s){
  live=view=s;localStorage.treeInstance=s.id;
  if(!s.steps[selected])selected='0';
  instances=await api('list');
}
async function change(op,branch=''){
  const key=live.id;
  await show(await api('change',{key,stamp:live.stamp,op,branch}));
}
function move(src,dest){
  if(!src||src==='0'||dest===src||dest.startsWith(src+'.'))return;
  return edit(d=>{
    const group=lookup(d,dest);
    const [moving]=lookup(d,parent(src)).splice(order(src),1);
    group.push(moving);
    return '0';
  });
}
function draw(box,plan,k){
  const node=plan.steps[k],state=view?.steps[k],group=node.kind==='sum';
  const branch=add(box,'div','','branch');
  const fail=!view&&fault===k;
  const el=action(branch,'node-'+k.replaceAll('.','-'),'',()=>{selected=k},
    ['cell',node.kind,state?.status,k===selected?'picked':'',fail?'fault':''].join(' '));
  add(el,'small',k+' · '+(state?labels[state.status]:fail?'模拟超时':group?'汇合':'计算'));
  add(el,'strong',labels[node.kind]+(group&&folds.has(k)?'　＋':''));
  add(el,'em',(group?node.children.length+' 个分支':node.value)+(state?.status==='done'?' → '+state.result:''));
  el.draggable=!view&&k!=='0';
  el.ondragstart=e=>{drag=k;e.dataTransfer.setData('text/plain',k)};
  el.ondragend=()=>{drag=null};
  if(group&&!view){
    el.ondragover=e=>{if(drag){e.preventDefault();el.classList.add('drop')}};
    el.ondragleave=()=>el.classList.remove('drop');
    el.ondrop=e=>{e.preventDefault();const src=drag;drag=null;run(()=>move(src,k))};
  }
  if(group&&!folds.has(k)){
    const sub=add(branch,'div','','children');
    for(const path of node.children)draw(sub,plan,path);
  }
}
function details(plan){
  const box=$('details'),k=selected,node=plan.steps[k];
  box.replaceChildren();
  add(box,'b',labels[node.kind]+' · '+k);
  if(node.kind==='sum'){
    add(box,'small','所有子节点成功后，按输入顺序汇总。');
    action(box,'fold',folds.has(k)?'展开':'折叠',()=>folds.has(k)?folds.delete(k):folds.add(k));
  }
  if(view){
    const step=view.steps[k];
    add(box,'p',labels[step.status]+' · 尝试 '+step.attempt+' 次');
    if(step.status==='done')add(box,'p','输入 '+(step.inputs.join(' + ')||node.value)+' → '+step.result);
    if(step.status==='failed'&&view===live)action(box,'retry','重试此分支',()=>change('retry',k),'primary');
    return;
  }
  if(node.kind==='sum'){
    for(const [title,id,value] of [['加计算','addLeaf',1],['加子图','addGroup',[1]]])
      action(box,id,title,()=>edit(d=>k+'.'+(lookup(d,k).push(value)-1)));
  }else{
    const select=add(box,'select');select.id='kind';select.setAttribute('aria-label','处理方式');
    for(const op of ['auto','finish','double'])select.add(new Option(labels[op]||'按奇偶自动选择',op));
    select.value=typeof lookup(data,k)==='number'?'auto':node.kind;
    const value=add(box,'input');value.id='value';value.type='number';value.value=node.value;value.setAttribute('aria-label','整数输入');
    action(box,'setLeaf','应用参数',()=>edit(d=>{
      if(!value.value||!Number.isSafeInteger(Number(value.value)))throw Error('请输入整数');
      const n=Number(value.value);
      lookup(d,parent(k))[order(k)]=select.value==='auto'?n:{kind:select.value,value:n};return k;
    }),'primary');
  }
  if(k!=='0'){
    const i=order(k),p=parent(k);
    for(const [id,text,dir] of [['up','上移',-1],['down','下移',1]]){
      const j=i+dir;
      action(box,id,text,()=>edit(d=>{
        const a=lookup(d,p);[a[i],a[j]]=[a[j],a[i]];return p+'.'+j;
      })).disabled=j<0||j>=lookup(data,p).length;
    }
    action(box,'remove','移除',()=>edit(d=>{lookup(d,p).splice(i,1);return p}));
  }
  action(box,'faultHere',fault===k?'取消超时':'模拟首次超时',()=>{fault=fault===k?'':k;storeDraft()});
  add(box,'p','拖到求和节点可移入分组。编辑后需重新选择故障点。奇数默认加一，偶数默认乘二。');
}
function history(){
  const track=$('track'),events=$('events');
  track.replaceChildren();events.replaceChildren();
  if(!live){add(track,'p','创建实例后，可逐步运行并回看每个事件。');return}
  const count=view.events.length;
  const replay=async position=>{view=await api('frame',{key:live.id,position})};
  add(track,'small','事件 '+count+' / '+live.events.length+' · 第 '+view.wave+' 批');
  const slider=add(track,'input');slider.type='range';slider.min=0;slider.max=live.events.length;
  slider.value=count;slider.setAttribute('aria-label','回看历史事件');
  slider.onchange=()=>run(()=>replay(Number(slider.value)));
  action(track,'backFrame','上一步',()=>replay(count-1)).disabled=!count;
  action(track,'resumeLive','当前状态',()=>{view=live}).disabled=view===live;
  live.events.forEach((e,i)=>{
    const button=action(events,'event-'+i,(i+1)+'　'+labels[e.event]+'　'+e.node,async()=>{
      await replay(i+1);selected=e.node;folds.clear();
    },e.event);
    add(button,'small',e.elapsed_ns===undefined?' · 操作员':' · 第 '+e.wave+' 批');
  });
}
function render(){
  const plan=view?.plan||draft.plan,phase=view?.status||'draft';
  const tools=$('toolbar'),left=$('draftTools');
  tools.replaceChildren();left.replaceChildren();
  $('phase').textContent=labels[phase];$('phase').dataset.state=phase;
  $('summary').textContent=(live?live.id.slice(0,8)+' · ':'')+Object.keys(plan.steps).length+' 节点 · '+plan.template.limits.workers+' 个工作线程上限';
  $('output').textContent=view?.output??'—';
  $('count').textContent=view?'已完成 '+Object.values(view.steps).filter(s=>s.status==='done').length+' / '+Object.keys(view.steps).length:'建立实例以运行当前草案';
  if(!view){
    action(left,'undo','撤销',()=>{
      ({data,draft,fault}=undo.pop());selected='0';folds.clear();storeDraft();
    }).disabled=!undo.length;
    action(left,'reset','载入示例',()=>edit(d=>{d.splice(0,d.length,...initial());return '0'}));
    action(tools,'launch','创建实例',async()=>show(await api('launch',{data,stamp:draft.stamp,fault})),'primary');
  }else{
    action(left,'fork','复制为草案',()=>openDraft(inputOf(plan)));
    action(left,'returnDraft','返回草案',()=>{
      live=view=null;selected='0';folds.clear();storeDraft();
    });
    for(const [op,label] of [['step','下一批'],['play','▶ 运行']]){
      action(tools,op,label,()=>change(op),op==='play'?'primary':'').disabled=phase!=='ready';
    }
    if(phase==='paused')add(left,'p','请点红色节点，重试失败分支后继续运行。');
  }
  $('tree').replaceChildren();draw($('tree'),plan,'0');details(plan);history();
  $('runs').replaceChildren();
  for(const item of instances){
    const el=action($('runs'),'run-'+item.id,item.id.slice(0,8),async()=>{
      folds.clear();selected='0';await show(await api('get',{key:item.id}));
    },live?.id===item.id?'selected':'');
    add(el,'span',labels[item.status]);
  }
}
run(async()=>{
  try{
    const saved=JSON.parse(localStorage.treeDraft||'null');
    if(saved){draft=await api('preview',{data:saved.data});data=saved.data;fault=saved.fault}
  }catch{data=initial()}
  if(!draft)draft=await api('preview',{data});
  instances=await api('list');
  if(instances.some(s=>s.id===localStorage.treeInstance))
    await show(await api('get',{key:localStorage.treeInstance}));
});
