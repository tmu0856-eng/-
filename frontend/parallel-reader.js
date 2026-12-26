/* 每个译段都挂在对应原文下面，保留引用锚点和可选文字。 */
function showParallelBlocks(rows) {
  for(const row of rows) {
    const block=document.getElementById('text-block-'+row.index);
    if(!block||block.querySelector('.parallel-translation'))continue;
    const text=document.createElement('div');
    text.className='parallel-translation';
    text.lang='zh-CN';
    text.textContent=row.text;
    block.append(text);
    block.querySelector('.block-translate').hidden=true;
    state.parallelBlocks.push(row);
  }
  if(state.parallelBlocks.length)$('#text-label').textContent=`对照阅读 · 已译 ${state.parallelBlocks.length} / ${state.readerPage.blocks.length} 段`;
}

async function translateParallel(index=null,plain=false) {
  const pg=state.readerPage, root=$('#page-text');
  if(!pg||!root||root.getAttribute('aria-busy')==='true')return;
  if(index!==null&&(state.translated||state.parallelBlocks.some(row=>row.index===index)))return;
  const buttons=[...document.querySelectorAll('[data-action="parallel-page"],[data-action="translate-page"],.block-translate')];
  const label=$('#text-label'),previous=label.textContent;
  const version=renderVersion;
  root.setAttribute('aria-busy','true');
  buttons.forEach(b=>b.disabled=true);
  label.textContent=index===null?'正在翻译当前页…':`正在翻译第 ${index+1} 段…`;
  try {
    const result=await post(`/api/papers/${state.reader}/${plain?'translate':'parallel'}`,
      index===null?{page:pg.page}:{page:pg.page,block_index:index});
    if(version!==renderVersion||!root.isConnected||state.readerPage!==pg)return;
    if(plain) {
      root.textContent=result.content;
      label.textContent='TRANSLATION / 中文译文';
      state.translated=true;
      state.parallelBlocks=[];
      $('#parallel-box').hidden=true;
    }else{
      if(state.translated)renderOriginalText(pg);
      showParallelBlocks(result.blocks);
    }
  } catch(error) {
    if(version===renderVersion&&root.isConnected){label.textContent=previous;fail(error);}
  } finally {
    root.removeAttribute('aria-busy');
    buttons.forEach(b=>b.disabled=false);
  }
}

function bindParallelReader(pg) {
  state.parallelBlocks=[];
  const image=$('#page-image'), pdf=$('#pdf-pane'), text=$('#text-pane');
  const blocks=[...text.querySelectorAll('.text-block')];
  let box=$('#parallel-box');
  if(!box) {
    box=document.createElement('div');box.id='parallel-box';
    box.setAttribute('aria-hidden','true');$('#pdf-page').append(box);
  }
  box.hidden=true;
  const areas=pg.blocks.map(({bbox},i)=>{
    if(!bbox||bbox.length!==4||!pg.width||!pg.height)return null;
    const [x,y,x1,y1]=bbox;
    if(!(x1>x&&y1>y))return null;
    return {i,x:x/pg.width,y:y/pg.height,w:(x1-x)/pg.width,h:(y1-y)/pg.height};
  }).filter(Boolean);
  const positions=new Map(areas.map(a=>[a.i,a]));
  let current=null;
  function mark(i) {
    if(current===i||state.translated)return;
    blocks[current]?.classList.remove('aligned-hit');
    current=i;blocks[i]?.classList.add('aligned-hit');
    const a=positions.get(i);
    box.hidden=!a;
    if(a)Object.assign(box.style,{left:a.x*100+'%',top:a.y*100+'%',width:a.w*100+'%',height:a.h*100+'%'});
  }
  // 记录由另一侧设置的实际滚动位置，避免浏览器异步触发 scroll 时互相回弹。
  const automatic=new Map();
  function scroll(pane,top) {
    pane.scrollTop=top;
    automatic.set(pane,pane.scrollTop);
  }
  function align(i,from,force=false) {
    mark(i);
    if(!force&&!state.sync||state.restoringReader)return;
    const a=positions.get(i);
    if(!a)return;
    const to=from===text?pdf:text;
    const r=to.getBoundingClientRect(),img=image.getBoundingClientRect();
    const top=to===pdf?img.top+a.y*img.height:blocks[i].getBoundingClientRect().top;
    const bottom=to===pdf?top+a.h*img.height:blocks[i].getBoundingClientRect().bottom;
    if(force||top<r.top+32||bottom>r.bottom&&top>r.top+to.clientHeight*.42)
      scroll(to,to.scrollTop+top-r.top-to.clientHeight*.27);
  }
  function synchronize(from,to) {
    if(!state.sync||state.restoringReader||automatic.get(from)===from.scrollTop)return;
    automatic.delete(from);
    if(!areas.length||state.translated) {
      scroll(to,from.scrollTop/Math.max(1,from.scrollHeight-from.clientHeight)*(to.scrollHeight-to.clientHeight));
      return;
    }
    const at=from.getBoundingClientRect().top+from.clientHeight*.32;
    const img=image.getBoundingClientRect();
    let best=null,distance=Infinity;
    for(const a of areas) {
      const rect=from===pdf?null:blocks[a.i].getBoundingClientRect();
      const top=rect?rect.top:img.top+a.y*img.height;
      const end=rect?rect.bottom:top+a.h*img.height;
      const delta=Math.max(0,top-at,at-end);
      if(delta<distance){best=a.i;distance=delta;}
    }
    if(best!==null)align(best,from,true);
  }
  pdf.onscroll=()=>synchronize(pdf,text);
  text.onscroll=()=>synchronize(text,pdf);
  image.onclick=e=>{
    if(state.translated)return;
    const rect=image.getBoundingClientRect(),x=(e.clientX-rect.left)/rect.width,y=(e.clientY-rect.top)/rect.height;
    const hit=areas.filter(a=>a.x<=x&&a.y<=y&&x<=a.x+a.w&&y<=a.y+a.h).sort((a,b)=>a.w*a.h-b.w*b.h)[0];
    if(hit)align(hit.i,pdf,true);
  };
  blocks.forEach((block,i)=>{
    const btn=document.createElement('button');
    btn.type='button';btn.className='block-translate';btn.textContent='译此段';
    btn.setAttribute('aria-label',`翻译第 ${i+1} 段`);
    btn.onclick=()=>translateParallel(i);
    block.prepend(btn);
    let timer;
    block.onmouseenter=()=>{
      align(i,text);
      if(state.hoverTranslate)timer=setTimeout(()=>{
        if(state.hoverTranslate&&block.isConnected&&block.matches(':hover')&&!$('#modal').open)translateParallel(i);
      },700);
    };
    block.onmouseleave=()=>clearTimeout(timer);
    block.onfocusin=()=>{if(!state.restoringReader)align(i,text);};
    block.onclick=e=>{if(!e.target.closest('button')&&!window.getSelection()?.toString())align(i,text,true);};
  });
}
