// A native view never needs a TCP port. Only the host can supply an absolute source path.
const bridge = location.origin === 'https://atlas.invalid' && globalThis.chrome?.webview;
export const native = Boolean(bridge);
let state, first, counter=0;
const pageId=crypto.randomUUID();
const active=new Map();
const windowKey=!native&&location.pathname==='/desktop.html'&&/^#window=[0-9a-f]{48}$/.test(location.hash)
  ?location.hash.slice(8):'';
if(windowKey)history.replaceState(null,'',location.pathname);

if(bridge) bridge.addEventListener('message',event=>{
  const data=event.data, pending=active.get(data.id);
  if(!pending)return;
  if(data.phase){
    window.dispatchEvent(new CustomEvent('atlas-progress',{detail:data}));
    return;
  }
  active.delete(data.id);
  if(data.ok)pending.resolve(data.result);
  else pending.reject(Error(data.error || '桌面请求失败'));
});

function send(fields){
  return new Promise((resolve,reject)=>{
    const id=pageId+'-'+ (++counter);
    active.set(id,{resolve,reject});
    bridge.postMessage({id,session:state?.session || '',...fields});
  });
}

export function cancel(id){
  if(active.has(id))bridge.postMessage({id,action:'cancel'});
}

export async function workspace(action='workspace',project=''){
  if(!native)return null;
  if(action==='workspace'){
    if(state)return state;
    first ||= send({action}).finally(()=>{first=null;});
    state=await first;
  }else{
    const next=await send({action,project});
    if(!next)return null;
    state=next;
  }
  return state;
}

export async function api(route,args={}){
  if(native){
    await workspace();
    return send({action:'api',route,args});
  }
  const headers={'Content-Type':'application/json'};
  if(windowKey&&route.startsWith('advice_'))headers['X-Atlas-Window']=windowKey;
  const response=await fetch('/api/'+route,{method:'POST',headers,
    body:JSON.stringify(args)});
  const data=await response.json();
  if(!response.ok)throw Error(data.error || '查询失败');
  return data;
}
