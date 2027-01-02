import {api,native} from './transport.js';

const label={matches:'与当前解释器一致',different:'版本有差异',unknown:'版本待确认'};
const eventNames={grant:'授权',revoke:'撤销',request:'请求'};
const fields={names:'问题和函数限定名',docs:'问题、函数限定名和文档摘录'};

export async function settings(ui,selected={}){
  const {el,button,row,sub,note,mono,modal,toast,dialog,ask,report,current,overview,context}=ui;
  const root=el('section','','settings');
  modal('隐私与环境',root);
  root.append(note('正在读取本机设置与工程声明…'));
  const info=await api('runtime_info');
  if(!root.isConnected||!dialog.open)return;
  const mode=overview.private?'私密只读':overview.consultations?'可选云咨询':'本地离线';
  const storage=overview.private?'索引和问答仅存在于内存中。切换项目或退出后清空。已禁用外部模型、历史项目和副本生成。系统缓存、剪贴板及浏览器由本机管理。':
    '解析和建图在本机完成。普通模式的源码索引、历史和副本保存在本机缓存中，未加密。敏感项目可使用私密只读模式。';
  root.replaceChildren(row(el('b',overview.project,'grow'),el('span',mode,'badge')),
    note(storage),
    sub('Python 环境 · 未运行目标项目'),
    row(mono('工作台 '+info.host),el('b',label[info.version],info.version==='matches'?'badge':'risk')));
  for(const c of info.constraints)root.append(mono(c.file+' · '+c.field+' '+(c.spec||'无法识别')+' · '+label[c.state]));
  root.append(note('依赖清单 · '+(info.manifests.join('、')||'根目录未发现常用清单')),
    note('锁文件 · '+(info.locks.join('、')||'未发现')),
    note('仅检查版本线索。未执行安装、导入或测试。项目依赖、系统服务和实际行为仍待核验。'));
  if(info.unreadable.length)root.append(el('p','未能读取 '+info.unreadable.join('、'),'risk'));
  if(info.warnings)root.append(el('p','解析告警 '+info.warnings+' 项，请在“索引与证据”核对缺口。','risk'));
  if(info.version==='different'){
    root.append(el('p','当前解释器与项目声明存在差异。可继续查看静态图，运行验证需要匹配的独立环境。','risk'));
  }
  if(overview.private)return;
  root.append(sub('私密只读启动'),mono(native?'CodeAtlas-Private.exe':'python -m atlas.desktop "项目目录" --private'),
    sub('使用自己的模型账号'));
  const area=el('div','','settings');
  root.append(area);
  const launch=native?'CodeAtlas.exe --allow-models':'python -m atlas.desktop "项目目录" --allow-models';
  if(!overview.consultations){
    area.append(note('此窗口不会请求外部模型。需要咨询时，在本机设置相应的用户环境变量，用以下命令单独启动。'),mono(launch));
  }else{
    area.append(note('咨询需要项目授权。只在点击发送后向所选服务商请求一次，费用由自己的账号承担。'));
  }
  let status;
  try{status=await api('advice_status');}
  catch(e){area.append(el('p',e.message,'risk'));return;}
  if(!root.isConnected||!dialog.open)return;
  for(const s of status.services){
    const g=s.grant;
    const tag=s.provider==='chat'?'DeepSeek · LLM':'百炼北京 · Embedding';
    area.append(row(el('b',tag,'grow'),el('span',!status.enabled?'未启用':s.configured?'已配置':'缺少密钥','badge')),
      mono(s.variable),note(s.model+' · '+s.host));
    if(g){
      const revoke=button('撤销授权',async()=>{
        if(!confirm('撤销本项目对此服务的授权？已发送的资料无法收回。'))return;
        revoke.disabled=true;
        await api('advice_revoke',{provider:s.provider,grant:g.id});
        await settings(ui);
      },'danger','revoke-'+s.provider);
      area.append(row(note(fields[g.scope]+' · 剩余 '+g.remaining+'/'+g.budget+' 次'),revoke));
    }
  }
  if(status.enabled){
    if(!report?.query||!report.candidates.length||report.stamp!==context.stamp){
      area.append(note('先用业务问题找到函数候选，再在此处查看发送范围。'));
    }else{
      const form=el('section','','settings');
      area.append(form);
      const select=(id,title,items)=>{
        const box=el('select');box.id=id;box.setAttribute('aria-label',title);
        for(const [k,t] of items)box.append(new Option(t,k));
        form.append(row(el('span',title,'grow'),box));return box;
      };
      const provider=select('adviceProvider','服务商',status.services.map(s=>[s.provider,s.model]));
      const scope=select('adviceScope','资料范围',Object.entries(fields));
      if(selected.provider)provider.value=selected.provider;
      if(selected.scope)scope.value=selected.scope;
      const previewArea=el('div','','settings');
      const keys=report.candidates.slice(0,5).map(c=>c.id);
      let revision=0;
      function invalidate(){revision++;previewArea.replaceChildren();}
      provider.onchange=scope.onchange=invalidate;
      const preview=button('预览实际请求',review,'secondary wide','advicePreview');
      form.append(note('最多 5 个候选。请检查问题和文档中是否有机密信息。授权范围适用于本项目后续同类咨询。'),
        preview,previewArea);
      async function review(){
        invalidate();
        const request={provider:provider.value,scope:scope.value,query:report.query,keys,...context};
        const rev=revision;
        const p=await api('advice_preview',request);
        const valid=()=>rev===revision&&form.isConnected&&dialog.open&&report===current();
        if(!valid())return;
        const data=el('pre',JSON.stringify(p.payload,null,2),'outbound');
        data.id='advicePayload';
        previewArea.append(note(p.service.host+p.service.path+' · '+p.bytes+' 字节'),data);
        if(!p.configured){previewArea.append(note('请先设置对应环境变量并重新启动。'));return;}
        if(!p.permitted){
          const budget=el('input');budget.type='number';budget.min='1';budget.max='100';budget.step='1';budget.value='1';
          budget.id='adviceBudget';budget.setAttribute('aria-label','请求次数上限');
          const grant=button('确认项目授权，暂不发送',async()=>{
            if(!valid()||!budget.reportValidity()||!budget.value)return;
            grant.disabled=true;
            await api('advice_grant',{...request,preview:p.token,budget:Number(budget.value)});
            if(valid()){toast('本项目授权已保存，请核对并单独发送。');await settings(ui,request);}
          },'secondary wide','authorizeAdvice');
          previewArea.append(el('p','需要新授权。此额度将替换该服务的旧授权。失败请求也扣次数，计费金额由服务商决定。','risk'),
            row(el('label','请求上限 · 1 至 100 次','grow'),budget),grant);
        }else{
          const send=button('发送本次请求 · 消耗 1 次',async()=>{
            if(!valid())return;
            send.disabled=true;preview.disabled=true;provider.disabled=true;scope.disabled=true;
            const result=await api('advice_send',{...request,preview:p.token});
            if(!valid())return;
            await settings(ui,request);
            if(!dialog.open||report!==current())return;
            const answer=el('section','','settings response');
            answer.id='adviceResult';
            answer.append(sub('咨询回执 · 剩余 '+result.remaining+' 次'));
            if(result.state!=='ok')answer.append(el('p','请求未完成 · '+result.state+'。未自动重试。','risk'));
            else{
              answer.append(note('模型建议仅供复核。打开候选后从本地源码重新追踪。'));
              if(result.key)answer.append(button(result.key,()=>{dialog.close();ask({key:result.key});},'candidate'));
              else answer.append(note('没有明确的入口建议。'));
              if(result.reason)answer.append(note(result.reason));
              if(result.scores)result.scores.forEach((v,i)=>answer.append(mono(v+' · '+keys[i])));
            }
            const body=dialog.querySelector('#dialogBody');
            body.prepend(answer);dialog.scrollTop=0;
          },'primary wide','sendAdvice');
          previewArea.append(note('剩余 '+p.grant.remaining+' 次。将发送上方内容，确认后无法撤回。'),send);
        }
        previewArea.scrollIntoView({block:'nearest'});
      }
    }
  }
  if(status.events.length){
    const log=el('details');
    log.append(el('summary','本项目近期授权与请求记录'));
    for(const e of status.events)log.append(mono(e.created+' UTC · '+eventNames[e.action]+' · '+e.provider+
      ' · '+fields[e.scope]+' · '+e.bytes+' B · '+e.state+' · 余 '+e.remaining));
    area.append(log);
  }
}
