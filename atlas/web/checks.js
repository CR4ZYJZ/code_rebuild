const state = {match:'类型匹配', review:'待核验', blocked:'存在冲突', unknown:'类型待核验',
  conflict:'类型冲突', missing:'缺少必填项', default:'默认值'};
const kinds = {normal:'', positional_only:'仅位置', keyword_only:'仅关键字',
  varargs:'可变位置参数', kwargs:'可变关键字'};
function element(tag, text, cls='') {
  const item = document.createElement(tag);
  item.textContent = text;
  item.className = cls;
  return item;
}
function block(name, value) {
  const item = element('div','','fact');
  item.append(element('small',name),element('span',value));
  return item;
}

export function contractView(contract) {
  const c = contract;
  const box = element('details','','contract');
  box.id = 'contract';
  box.append(element('summary','节点契约 · '+c.inputs.length+' 入参 → '+(c.output || '待确认')));
  box.append(element('small',(c.profile ? '工单样例声明 · '+c.profile : 'Python 静态提取')+
    ' · '+c.mode+(c.generator?' · 生成器':'')+(c.decorated?' · 装饰器':'')+' · v'+c.schema));
  for (const p of c.inputs) {
    const requirement = p.required?'必填':p.default == null?'可选':'默认 '+p.default;
    box.append(block(p.name, [p.type || '类型未知',requirement,kinds[p.kind]].filter(Boolean).join(' · ')));
  }
  box.append(block('返回', (c.output || '未知')+' · '+({
    annotation:'类型注解', literal:'字面量推断', implicit:'无显式返回值',
    unknown:'需确认', profile:'样例契约',manual:'人工登记'})[c.output_basis]),
    block('写入',c.writes.join('、') || (c.profile?'样例未声明写入':'未检出，需核验')),
    block('显式异常',c.raises.join('、') || '未检出'));
  return box;
}

// One editor belongs to one graph snapshot and one selected mutation.
export function editor(api, box, button, spec, commit) {
  let revision = 0, overrides = {}, current;
  const prefix = button.id;
  async function check() {
    const seq = ++revision;
    current = null;
    button.disabled = true;
    box.replaceChildren(element('small','正在核对端口…'));
    const request = spec();
    let result;
    try {
      result = await api('assess', {...request,bindings:overrides});
    } catch (e) {
      if (seq === revision) box.replaceChildren(element('p', e.message, 'risk'));
      return;
    }
    if (seq !== revision || !box.isConnected) return;
    current = result;
    const status = element('strong',state[result.status],'verdict');
    status.id = prefix+'Status';
    status.dataset.status = result.status;
    box.replaceChildren(status);
    for (const binding of result.bindings) {
      const [step,name] = binding.port.split('.');
      const label = element('label','','mapping');
      label.append(element('span',(step==='via'?'插入':'下游')+' · '+name+' ← '+(binding.expected || '?')+
        (binding.required?' *':'')),element('small',state[binding.status],binding.status));
      const select = element('select','');
      select.dataset.port = binding.port;
      select.add(new Option(binding.required?'未绑定':'默认值 · '+binding.default,''));
      for (const [value,source] of Object.entries(result.choices)) {
        if (step === 'via' && value === 'result') continue;
        select.add(new Option(source.label+' · '+(source.type || '?'),value));
      }
      select.value = binding.selected;
      select.onchange = () => { overrides[binding.port] = select.value; check(); };
      label.append(select);
      box.append(label);
    }
    for (const note of result.notes) box.append(element('p',note,'risk'));
    if (request.via && !request.order) box.append(element('p','草案边无原调用点，需重新核对之前的绑定。','risk'));
    button.disabled = result.status === 'blocked';
  }
  button.onclick = () => {
    if (!current || button.disabled) return;
    commit(current,{...overrides});
  };
  return () => { overrides = {}; check(); };
}

export function impactLines(info) {
  if (!info) return ['无变更'];
  const lines = ['原调用图 · 上下游各 '+info.depth+' 跳'+(info.truncated?' · 已截断':''),
    '直接涉及 · '+info.direct.join('、'), '关联模块 · '+info.modules.join('、'),
    '写入线索 · '+(info.writes.join('、') || '无已知写入'),
    '异常线索 · '+(info.raises.join('、') || '无显式异常')];
  for (const [heading, paths] of [['上游',info.upstream],['下游',info.downstream]]) {
    for (const item of paths) {
      lines.push(heading+' · '+item.path.map((key,i)=>key+(item.lines[i]?' L'+item.lines[i]:'')).join(' → '));
    }
  }
  for (const chain of info.cycles) lines.push('环路 · '+chain.join(' → '));
  return lines.concat(info.notes);
}

export function bindingLines(edges) {
  const lines = [];
  for (const check of new Set(edges.map(e=>e.check).filter(Boolean))) {
    const chain = [check.source,check.via,check.target].filter(Boolean).join(' → ');
    lines.push(chain+' · '+state[check.status]+(check.line?' · L'+check.line:' · 草案关系'));
    if (check.condition) lines.push('原条件 · '+check.condition);
    for (const b of check.bindings) {
      const choice = check.choices[b.selected];
      const value = choice ? choice.label+' ('+(choice.type || '?')+')' :
        b.status==='default'?'默认值 '+b.default:'未绑定';
      lines.push(b.port+' ('+(b.expected || '?')+') ← '+value+' · '+state[b.status]);
    }
    if (check.via && edges.filter(e => e.check === check).length !== 2) {
      lines.push('该插入的关联边已再次变更，上述原始绑定需要复核。');
    }
    lines.push(...check.notes);
  }
  return lines;
}

export async function renderImpact(api, draft, panel, report) {
  const delta = draft.delta();
  const count = delta.added.length + delta.removed.length + Object.keys(delta.moves).length;
  if (!count) {
    draft.impact = null;
    panel.hidden = true;
    return;
  }
  report.disabled = true;
  panel.textContent = '正在计算影响范围…';
  let info;
  try {
    info = await api('impact',delta);
  } catch (err) {
    panel.textContent = err.message+'。请重新加载索引。';
    return;
  }
  if (!panel.isConnected) return;
  draft.impact = info;
  const title = element('summary','影响分析 · '+info.direct.length+' 直接 / '+info.upstream.length+
    ' 上游 / '+info.downstream.length+' 下游'+(info.truncated?' · 截断':''));
  panel.id = 'impactSummary';
  panel.replaceChildren(title,element('p',impactLines(info).join('\n')));
  report.disabled = false;
}
