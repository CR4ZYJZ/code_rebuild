// Project only the current answer. Preserve real site IDs when folding a shared descendant.
const $ = id=>document.getElementById(id);
const W=186, dx=278;
const svg=(name,attrs={})=>{
  const n=document.createElementNS('http://www.w3.org/2000/svg',name);
  for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);
  return n;
};
function tag(name,cls,text){
  const n=document.createElement(name);
  n.className=cls;
  n.textContent=text;
  return n;
}
const token=e=>e.source+'#'+e.order;
const put=(elem,x,y)=>{elem.style.left=x+'px';elem.style.top=y+'px';};
const clamp=(x,min,max)=>Math.max(min,Math.min(max,x));

export class Board {
  constructor(inspect){
    this.inspect=inspect;
    this.board=$('board');
    this.space=$('space');
    this.data=null;
    this.z=1;
    this.x=this.y=0;
    $('fit').onclick=()=>this.fit(true);
    $('plus').onclick=()=>this.scale(1.17);
    $('minus').onclick=()=>this.scale(1/1.17);
    $('expandAll').onclick=()=>{this.folded.clear();this.draw();};
    this.board.onwheel=e=>{
      e.preventDefault();
      const rect=this.board.getBoundingClientRect();
      this.scale(Math.exp(-e.deltaY*.0015),e.clientX-rect.left,e.clientY-rect.top);
    };
    this.board.onpointerdown=e=>{
      if(e.target.closest('button,.site,.fn,#zoom')||e.button!==0)return;
      this.board.setPointerCapture(e.pointerId);
      this.drag=[e.clientX-this.x,e.clientY-this.y];
      this.board.classList.add('panning');
    };
    this.board.onpointermove=e=>{
      if(!this.drag)return;
      this.x=e.clientX-this.drag[0];
      this.y=e.clientY-this.drag[1];
      this.transform();
    };
    this.board.onlostpointercapture=()=>{this.drag=null;this.board.classList.remove('panning');};
    new ResizeObserver(()=>{
      if(this.width && this.compact!==this.tight())this.draw();
      else this.fit();
    }).observe(this.board);
  }
  tight(){
    return this.board.clientHeight<520 || this.rows>6;
  }
  transform(){
    this.space.style.transform='translate('+this.x+'px,'+this.y+'px) scale('+this.z+')';
    $('scale').textContent=Math.round(this.z*100)+'%';
  }
  scale(amount,px=this.board.clientWidth/2,py=this.board.clientHeight/2){
    const z=clamp(this.z*amount,.06,2.4);
    this.x=px-(px-this.x)*z/this.z;
    this.y=py-(py-this.y)*z/this.z;
    this.z=z;
    this.transform();
  }
  fit(full=false){
    if(!this.width||!this.board.clientWidth)return;
    const w=this.board.clientWidth,h=this.board.clientHeight-47;
    this.z=clamp(Math.min((w-44)/this.width,(h-26)/this.height),full?.04:.56,1.18);
    this.x=Math.max(18,(w-this.width*this.z)/2);
    this.y=Math.max(12,(h-this.height*this.z)/2);
    if(!full&&this.height*this.z>h){
      const root=this.positions.get(this.data.key);
      this.y=h/2-(root.y+this.cardHeight/2)*this.z;
      this.x=Math.min(this.x,w/2-(root.x+W/2)*this.z);
    }
    this.transform();
  }
  show(report){
    this.data=report;
    this.folded=new Set();
    this.current=report?.key;
    this.selectedEdge=null;
    this.draw();
  }
  select(key,edge){
    this.current=key;
    this.selectedEdge=edge?token(edge):null;
    for(const el of this.space.querySelectorAll('.fn')){
      el.classList.toggle('selected',el.dataset.key===key);
    }
    for(const el of this.space.querySelectorAll('.site')){
      el.classList.toggle('chosen',el.dataset.site===this.selectedEdge);
    }
    for(const el of $('branches').querySelectorAll('button')){
      el.classList.toggle('chosen',el.dataset.site===this.selectedEdge);
    }
  }
  selectSite(e){
    this.select(e.source,e);
    this.inspect(e.source,e.line,e);
  }
  layout(){
    const r=this.data;
    const nodes=new Map(r.nodes.map(n=>[n.id,n]));
    const signed=new Map([[r.key,0]]);
    const children=new Set();
    const visible=new Set([r.key]);
    // Use the direction of first discovery. Never hide a second path to a shared node.
    const queue=[r.key];
    for(const k of queue){
      for(const e of r.edges){
        const forward=e.source===k;
        if(!forward && e.target!==k)continue;
        const next=forward?e.target:e.source;
        const a=nodes.get(k), b=nodes.get(next);
        if(!b || b.level!==a.level+1 || (forward?r.direction==='in':r.direction==='out'))continue;
        children.add(k);
        if(this.folded.has(k)||visible.has(next))continue;
        visible.add(next);queue.push(next);
        signed.set(next,(forward?1:-1)*b.level);
      }
    }
    const columns=new Map();
    for(const n of r.nodes){
      if(!visible.has(n.id))continue;
      const level=signed.get(n.id);
      if(!columns.has(level))columns.set(level,[]);
      columns.get(level).push(n);
    }
    const min=Math.min(...columns.keys()),max=Math.max(...columns.keys());
    this.width=(max-min)*dx+W;
    this.rows=Math.max(...[...columns.values()].map(c=>c.length));
    this.compact=this.tight();
    this.space.classList.toggle('compact',this.compact);
    const dy=this.compact?72:108, H=this.compact?56:80;
    this.cardHeight=H;
    this.height=(this.rows-1)*dy+H;
    const pos=new Map();
    for(const [level,col] of columns){
      col.forEach((n,i)=>{
        const x=(level-min)*dx;
        const y=(this.height-H)/2+(i-(col.length-1)/2)*dy;
        pos.set(n.id,{x,y,n,children:children.has(n.id)});
      });
    }
    this.positions=pos;
    return r.edges.filter(e=>{
      if(!visible.has(e.source)||!visible.has(e.target))return false;
      const a=nodes.get(e.source),b=nodes.get(e.target);
      return a.level===b.level||!this.folded.has(a.level<b.level?a.id:b.id);
    });
  }
  edge(canvas,e,route,index,count){
    const a=this.positions.get(e.source), b=this.positions.get(e.target);
    const H=this.cardHeight;
    const from=a.x+W, end=b.x, y1=a.y+H/2, y2=b.y+H/2;
    const offset=(index-(count-1)/2)*18;
    let d,x,y;
    if(end>from){
      const gap=end-from;
      const midX=from+gap*.54;
      d='M'+from+' '+y1+' C'+midX+' '+(y1+offset*1.4)+' '+midX+' '+(y2+offset*1.4)+' '+(end-3)+' '+y2;
      x=from+gap*.52;y=(y1+y2)/2+offset;
    }else if(a===b){
      d='M'+(a.x+W-56)+' '+a.y+' c0 -34 40 -34 40 -3';
      x=a.x+W-36;y=a.y-23;
    }else if(a.x===b.x){
      const right=from+34+Math.abs(offset);
      d='M'+from+' '+y1+' C'+right+' '+y1+' '+right+' '+y2+' '+(from+3)+' '+y2;
      x=right-5;y=(y1+y2)/2;
    }else{
      x=(a.x+b.x+W)/2;y=Math.min(a.y,b.y)-16+offset;
      d='M'+(a.x+W/2)+' '+a.y+' Q'+x+' '+(y-20)+' '+(b.x+W/2)+' '+(b.y-3);
    }
    const cls=route?'route':e.condition?'conditional':'normal';
    const g=svg('g',{class:'site '+cls,'data-site':token(e),'data-line':e.line,role:'button',
        tabindex:0,'aria-label':e.source+' 第 '+e.line+' 行 '+e.condition+' 调用 '+e.target});
    const title=svg('title');
    title.textContent=e.source+' · L'+e.line+(e.condition?' · '+e.condition:'')+' → '+e.target;
    const hit=svg('path',{d,class:'hitArea'});
    const path=svg('path',{d,class:'wire','marker-end':'url(#end-'+cls+')'});
    const w=22+String(e.line).length*6;
    const rect=svg('rect',{x:x-w/2,y:y-10,width:w,height:20,rx:6});
    const text=svg('text',{x,y:y+3.8,'text-anchor':'middle'});
    text.textContent='L'+e.line;
    g.append(title,hit,path,rect,text);
    g.onclick=()=>this.selectSite(e);
    g.onkeydown=event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();g.onclick();}};
    canvas.append(g);
  }
  card({x,y,n,children}){
    const root=n.id===this.data.key;
    const card=tag('div','fn'+(root?' root':''),'');
    put(card,x,y);
    card.dataset.key=n.id;
    const main=tag('button','mainCard','');
    const short=n.name.split('.').pop();
    const title=n.title===n.name?short:n.title;
    const name=tag('strong','',title);
    const head=tag('span','fnHead','');
    head.append(tag('i','',root?'↳':'ƒ'),name);
    const path=n.path.split('/').pop()+' · L'+n.line;
    main.title=n.title+'\n'+n.id+' · L'+n.line;
    main.append(head,tag('span','fnName',n.name),tag('span','fnFile',path));
    main.onclick=()=>{this.select(n.id);this.inspect(n.id,n.line);};
    card.append(main);
    if(children){
      const folded=this.folded.has(n.id);
      const toggle=tag('button','fold',folded?'+':'−');
      toggle.title=(folded?'展开':'收起')+'下一层';
      toggle.setAttribute('aria-label',toggle.title+' '+short);
      toggle.onclick=()=>{
        if(folded)this.folded.delete(n.id);else this.folded.add(n.id);
        this.draw();
        if(!this.positions.has(this.current))main.onclick();
      };
      card.append(toggle);
    }
    this.space.append(card);
  }
  draw(){
    const r=this.data;
    this.space.replaceChildren();
    $('empty').hidden=Boolean(r?.nodes.length);
    $('zoom').hidden=$('mapHint').hidden=!$('empty').hidden;
    $('expandAll').disabled=!this.folded.size;
    this.width=0;
    if(!r?.nodes.length){
      $('branches').replaceChildren();
      $('empty').textContent=r?.summary||'没有可浏览的 Python 函数。请检查目录和解析提示。';
      return;
    }
    const edges=this.layout();
    $('branches').replaceChildren();
    const canvas=svg('svg',{width:this.width,height:this.height,class:'wires'});
    const defs=svg('defs');
    for(const [kind,fill] of [['normal','#89a4b1'],['conditional','#c98237'],['route','#009b84']]){
      const marker=svg('marker',{id:'end-'+kind,markerWidth:6,markerHeight:7,refX:5,refY:3.5,orient:'auto'});
      marker.append(svg('path',{d:'M0 0L6 3.5 0 7Z',fill}));
      defs.append(marker);
    }
    canvas.append(defs);
    this.space.append(canvas);
    const route=new Set(r.path.map(token));
    const pairs=new Map();
    for(const e of edges){
      const id=e.source+'\n'+e.target;
      if(!pairs.has(id))pairs.set(id,[]);
      pairs.get(id).push(e);
    }
    for(const list of pairs.values())list.forEach((e,i)=>this.edge(canvas,e,route.has(token(e)),i,list.length));
    for(const obj of this.positions.values())this.card(obj);
    const guards=edges.filter(e=>e.condition);
    if(guards.length){
      $('branches').append(tag('span','branchTitle','条件分支'));
      for(const e of guards){
        const target=this.positions.get(e.target).n;
        const b=tag('button','',target.title||target.name);
        b.setAttribute('aria-label','L'+e.line+' '+e.condition+' → '+target.name);
        b.prepend(tag('b','', 'L'+e.line));
        b.dataset.site=token(e);
        b.title=e.condition+'\n'+e.source+' → '+e.target;
        b.onclick=()=>this.selectSite(e);
        $('branches').append(b);
      }
    }
    this.select(this.current,edges.find(e=>token(e)===this.selectedEdge));
    this.fit();
  }
}
