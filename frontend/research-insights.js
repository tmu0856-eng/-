/* 图谱与研究方向共用同一批论文，原文按钮保留实际版本和页码。 */
function insightTabs(active) {
  return '<div class="tabs" aria-label="引用分析视图">'+
    [['network','引用网络'],['paths','演进路径'],['gaps','研究空白']].map(([id,name])=>
      `<button class="tab ${active===id?'active':''}" data-action="insight-tab" data-kind="${id}" aria-pressed="${active===id}">${name}</button>`).join('')+'</div>';
}

function paperLink(pid,page=1,label='阅读原文',excerpt='') {
  return `<button class="btn small ghost" data-action="edge-source" data-id="${esc(pid)}" data-page="${page}" data-excerpt="${esc(excerpt)}">${esc(label)} ↗</button>`;
}

function renderPaths(graph) {
  const byId=new Map(graph.nodes.map(n=>[n.id,n]));
  const order=[...graph.nodes].sort((a,b)=>graph.lineages[b.id].length-graph.lineages[a.id].length||b.rank-a.rank);
  const focus=byId.get(state.pathFocus)||order[0];
  if(!focus)return '<div class="panel empty-state">请先导入论文，再查看引用路径。</div>';
  state.pathFocus=focus.id;
  const chain=graph.lineages[focus.id];
  const step=(id,i)=>{
    const n=byId.get(id),edge=i&&graph.edges.find(e=>e.source===id&&e.target===chain[i-1]);
    return `<article class="path-step ${id===focus.id?'path-current':''}"><div class="path-date">${esc(n.published||n.year||'日期未知')}</div>
      <div class="path-card"><div class="insight-meta">${id===focus.id?'当前论文':i<chain.indexOf(focus.id)?'前序文献':'后续文献'} · 库内被引 ${n.in_degree} 次</div>
      <h3>${esc(n.title)}</h3>${n.abstract?`<p>${esc(n.abstract.slice(0,280))}${n.abstract.length>280?'…':''}</p>`:''}
      ${edge?`<details class="path-proof" data-edge="${graph.edges.indexOf(edge)}"><summary>引用上一节点的依据 · 第 ${edge.page} 页</summary><blockquote>${esc(edge.evidence)}</blockquote>${paperLink(edge.source_paper_id,edge.page,'查看引用原页',edge.evidence)}<div class="path-context"></div></details>`:''}
      <div class="btn-row">${paperLink(id)}<button class="btn small" data-action="graph-node" data-id="${esc(id)}">全部引用关系</button></div></div></article>`;
  };
  const neighbors=graph.edges.filter(e=>e.source===focus.id||e.target===focus.id);
  return `<section class="panel insight-panel"><label for="path-focus">以这篇论文为中心</label>
    <select class="field" id="path-focus">${order.map(n=>`<option value="${esc(n.id)}" ${n.id===focus.id?'selected':''}>${esc(n.title)}</option>`).join('')}</select>
    <p class="muted">依发表时间展示一条经过所选论文的最长引用链，等长时优先展示库内中心度较高的路径。引用关系不能直接证明技术传承。</p>
    <div class="path-list">${chain.map(step).join('')}</div>
    ${chain.length===1?'<p class="notice">当前没有能确认先后顺序的引用链，可在下方核对直接引用。</p>':''}
    <h3>直接引用关系 · ${neighbors.length}</h3>
    ${neighbors.map(e=>{const prior=e.source===focus.id, n=byId.get(prior?e.target:e.source);return `<div class="relation-row"><span>${prior?'引用了':'被引用于'} · ${esc(n.published||'日期未知')}${e.chronological?'':' · 时序待核对'}</span><button class="path-select" data-action="path-focus" data-id="${esc(n.id)}">${esc(n.title)}</button>${paperLink(e.source_paper_id,e.page,'第 '+e.page+' 页',e.evidence)}</div>`;}).join('')||'<p class="muted">库中未匹配到直接引用。</p>'}</section>`;
}

function gapForm() {
  const papers=readyPapers(), chosen=new Set((state.gapSelection||[]).filter(id=>papers.some(p=>p.id===id)));
  return `<section class="panel insight-panel"><div class="gap-heading"><div><h2>从论文里找研究问题</h2>
    <p class="muted">最多选 20 篇提取方向，默认取最近入库的 20 篇。系统在整个文献库中查找后续证据，合并重复方向，最多展示 12 项。</p></div>
    <button class="btn primary" id="scan-gaps" ${papers.length?'':'disabled'}>分析研究方向</button></div>
    <details class="gap-scope"><summary id="gap-count">${chosen.size?'已选 '+chosen.size+' 篇':'选择起始文献'}</summary>
    <div class="gap-options">${papers.map(p=>`<label><input type="checkbox" value="${esc(p.id)}" ${chosen.has(p.id)?'checked':''}> ${esc(p.title)} ${p.version?'v'+esc(p.version):''}</label>`).join('')}</div></details>
    <div class="insight-options"><label><input type="checkbox" id="gap-judge" ${state.status.llm_configured?'':'disabled'}> 用模型逐条核验后续原文</label><label><input type="checkbox" id="gap-latest"> 在 arXiv 补查近期论文</label></div>
    <p class="muted">默认只查本地。模型核验将发送候选原文，最多调用 12 次。联网补查仅发送前 3 项的主题词。</p>
    <div id="gap-results" aria-live="polite"></div></section>`;
}

function gapItem(f,i) {
  const cited=f.candidates.find((c,j)=>f.ref==='E'+(j+1));
  return `<article class="gap-item"><div class="gap-heading"><span class="gap-verdict">${esc(f.verdict)}</span>
    <span class="insight-meta">${esc(f.publication?.date||'日期未知')} · ${f.origins.length} 处来源</span></div>
    <p class="gap-statement">${esc(f.statement)}</p>
    ${f.origins.map(o=>`<div class="gap-source"><span>${esc(o.title)}</span>${paperLink(o.paper_id,o.page,'原文第 '+o.page+' 页',f.statement)}</div>`).join('')}
    ${cited&&f.quote?`<blockquote>${esc(f.quote)} ${paperLink(cited.paper_id,cited.page,'核对后续证据',f.quote)}</blockquote>`:''}
    ${f.reason?`<p class="muted">${esc(f.reason)}</p>`:''}
    ${f.candidates.length?`<details class="path-proof"><summary>相关原文 · ${f.candidates.length} 条</summary>${f.candidates.map(c=>`<section><strong>${esc(c.title)}</strong><p class="muted">${esc(c.publication?.date||'日期未知')} · ${c.is_later?'晚于原论文':'先后待核对'}</p><blockquote>${esc(c.text)}</blockquote>${paperLink(c.paper_id,c.page,'第 '+c.page+' 页',c.text)}</section>`).join('')}</details>`:''}
    ${f.latest_search?`<p class="muted">近期摘要线索</p>${esc(f.latest_search.error||'')||f.latest_search.candidates.map(c=>`<p><a href="https://arxiv.org/abs/${encodeURIComponent(c.arxiv_id)}" target="_blank" rel="noopener">${esc(c.title)} ↗</a></p>`).join('')||'<p>本次没有返回候选。</p>'}`:''}
    ${f.verdict==='已解决'?'':`<button class="btn small" data-action="gap-write" data-index="${i}">带入研究提纲 ↗</button>`}</article>`;
}

function showGapResults() {
  const report=state.gapReport, box=$('#gap-results');
  if(!report||!box)return;
  const resolved=report.items.length-report.open_count;
  const shown=report.items.map((f,i)=>({f,i})).filter(({f})=>state.showResolved||f.verdict!=='已解决');
  box.innerHTML=`<div class="gap-heading gap-summary"><strong>已分析 ${report.examined} 篇 · 待研究或核实 ${report.open_count} 项</strong>
    ${resolved?`<button class="btn small" data-action="gap-toggle">${state.showResolved?'隐藏':'显示'}已解决的 ${resolved} 项</button>`:''}</div>
    <p class="muted">未检索到证据不能证明问题仍未解决。${report.model_used?'判断依据可在各条目中核对。':'本次仅按原文相似度提供线索。'}</p>
    ${shown.map(({f,i})=>gapItem(f,i)).join('')||`<p class="notice">${resolved?'已过滤已解决的方向。':'未提取到明确的局限或未来方向，可更换起始文献。'}</p>`}`;
}

function bindGapForm() {
  const button=$('#scan-gaps');
  const selected=()=>[...document.querySelectorAll('.gap-options input:checked')].map(x=>x.value);
  $('.gap-options').onchange=e=>{
    if(selected().length>20){e.target.checked=false;toast('一次最多选择 20 篇');}
    $('#gap-count').textContent=selected().length?'已选 '+selected().length+' 篇':'选择起始文献';
  };
  button.onclick=async()=>{
    const box=$('#gap-results'),ids=selected();
    button.disabled=true;box.innerHTML=loading('正在检索研究方向与相关原文…');
    try{
      const result=await post('/api/research/gaps',{paper_ids:ids,judge:$('#gap-judge').checked,check_latest:$('#gap-latest').checked});
      if(!box.isConnected)return;
      state.gapReport=result;state.gapSelection=ids;state.showResolved=false;showGapResults();
    }catch(e){fail(e,box);}finally{button.disabled=false;}
  };
  showGapResults();
}

function setPathFocus(id) {
  state.pathFocus=id;
  $('#path-body').innerHTML=renderPaths(state.graph);
  const select=$('#path-focus');
  if(select)select.onchange=()=>setPathFocus(select.value);
  for(const detail of document.querySelectorAll('.path-proof[data-edge]')){
    const edge=state.graph.edges[Number(detail.dataset.edge)];
    detail.ontoggle=()=>{if(detail.open)loadPathContext(detail,edge);};
  }
}

function writeFromGap(item) {
  const sources=[...item.origins,...item.candidates];
  state.selected=new Set(sources.map(x=>x.paper_id).filter(id=>readyPapers().some(p=>p.id===id)).slice(0,20));
  if(!state.selected.size){toast('来源文献已移除，请重新分析。');return;}
  state.writingKind='outline';
  state.writingIdea=[`研究问题（作者原文）\n${item.statement}`,
    `当前核验结果为“${item.verdict}”。请先核实问题是否仍然存在，提出可检验的假设、对照方法和评价指标。`,
    ...item.origins.map(o=>`来源《${o.title}》第 ${o.page} 页`),
    ...item.candidates.map((c,i)=>`相关线索 E${i+1}《${c.title}》第 ${c.page} 页`),
    item.quote?`核验引文 ${item.ref} “${item.quote}”`:''].filter(Boolean).join('\n\n').slice(0,11500);
  state.writingSourceHint=`来自研究空白分析，已选中 ${state.selected.size} 篇相关文献。`;
  state.writingOutput='';
  location.hash='writing';
}

// 只在展开引用依据时解析正文编号，避免一次读取整条路径的所有 PDF。
async function loadPathContext(detail,edge) {
  const box=detail.querySelector('.path-context');
  if(box.childElementCount)return;
  box.innerHTML=loading('正在定位正文引用…');
  try{
    const refs=await loadReaderReferences(edge.source_paper_id);
    if(!box.isConnected)return;
    const entry=refs.find(r=>r.page===edge.page&&r.text.slice(0,5000)===edge.evidence);
    if(!entry||entry.ambiguous_label||!entry.occurrences?.length){
      box.innerHTML='<p class="muted">未定位到明确的正文引用编号，可查看上方参考条目。</p>';
      return;
    }
    box.innerHTML='<p class="muted">正文中的引用语境</p>';
    for(const item of entry.occurrences.slice(0,3)){
      const button=document.createElement('button');
      button.className='citation-location';
      button.innerHTML=`<strong>第 ${item.page} 页 · ${esc(item.marker)}</strong><span>${esc(item.excerpt)}</span>`;
      button.onclick=()=>readPaper(edge.source_paper_id,item.page,item.bbox,{...item,kind:'citation'});
      box.append(button);
    }
  }catch(error){fail(error,box);}
}
