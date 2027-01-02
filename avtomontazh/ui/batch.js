/* Batch production workspace and review inbox. Uses the existing local
   library, renderer and durable queue. */
(() => {
  'use strict';
  const sec=$('#secQueue'),queue=sec?.querySelector('.qwrap');
  if(!sec||!queue)return;
  const node=(tag,cls,html)=>{const e=document.createElement(tag);e.className=cls;if(html)e.innerHTML=html;return e;};
  const tabs=node('div','batch-tabs',`
    <button type="button" class="b2 accent" id="batchPrepare">${icon('sliders')} Підготовка пакета</button>
    <button type="button" class="b2" id="batchQueue">${icon('queue')} Виконання <span id="batchQueueCount"></span></button>
    <span class="sp"></span><span class="hint2">Пісні → фрагменти → оформлення → створення</span>`);
  const panel=node('div','batch-panel',`
    <div class="batch-grid">
      <section class="batch-library">
        <div class="batch-head"><div><b>1. Пісні</b><small>Лише пісні без готових роликів у будь-якій вкладці.</small></div><button type="button" class="b2 small" id="batchReload" title="Оновити бібліотеку">↻</button></div>
        <div class="batch-search"><input type="search" class="search" id="batchSearch" placeholder="Назва або виконавець…" aria-label="Пошук пісень">
          <button class="b2 small" type="button" id="batchSelectAll">Вибрати показані</button>
          <button class="b2 small ghost" type="button" id="batchClear">Зняти вибір</button></div>
        <div class="batch-list" id="batchSongs" aria-label="Пісні для пакета"></div>
        <div class="batch-footnote" id="batchListInfo">Завантаження бібліотеки…</div>
      </section>
      <div class="batch-right">
        <section class="batch-card">
          <div class="batch-head"><div><b>2. Спільні параметри</b><small>Застосовуються до всіх пісень. Деталі оформлення — з поточного стилю.</small></div></div>
          <div class="batch-form">
            <label>Довжина автофрагмента, с<input id="batchLength" type="number" min="2" max="600" step="1" value="30"></label>
            <label>Формат<select id="batchFormat"></select></label>
            <label>Розпізнавання<select id="batchQuality"><option value="fast">Швидко</option><option value="balanced">Баланс</option><option value="accurate">Точно</option></select></label>
            <label>Мова<select id="batchLang"></select></label>
            <label>Гучність, %<input type="number" id="batchVol" min="20" max="300" value="100"></label>
            <div>Додатково <span class="batch-checks"><label><input type="checkbox" id="batch8d">8D</label><label><input type="checkbox" id="batchMp3">MP3</label><label><input type="checkbox" id="batchDraft">Чернетка</label></span></div>
          </div>
          <details class="batch-templates" open><summary>Шаблони <span id="batchTemplateCount"></span></summary>
            <p class="hint2">Один шаблон — один ролик на пісню. Можна вибрати кілька.</p>
            <div class="batch-tpls" id="batchTemplates"></div>
          </details>
        </section>
        <section class="batch-card batch-detail">
          <div class="batch-head"><div><b>3. Фрагмент пісні</b><small>Автоматично для всіх або вручну для конкретної пісні.</small></div></div>
          <div id="batchSongDetail" class="batch-detail-empty">Натисни назву пісні зліва, щоб вибрати її фрагмент.</div>
        </section>
      </div>
    </div>
    <div class="batch-submit"><div><b id="batchTotal">0 пісень · 0 роликів</b><span id="batchStatus">Автовибір фрагментів виконується у фоні.</span></div><button class="b2 accent" id="batchSubmit" type="button" disabled>${icon('play')} Створити пакет</button></div>`);
  queue.before(tabs,panel);sec.classList.add('batch-workspace');
  let saved={};try{saved=JSON.parse(LS.get('avt_batch_prefs','{}'))||{};}catch(_){}
  const B={songs:[],selected:new Set(saved.ids||[]),entries:new Map(Object.entries(saved.entries||{})),focus:saved.focus||null,opened:false,loading:false,poll:null,templateKeys:new Set(saved.templates||[]),saving:false,mode:saved.mode==='queue'?'queue':'prepare',detailsToken:0,init:false,queueState:null};
  const prefsIds=['batchLength','batchFormat','batchLang','batchQuality','batchVol','batch8d','batchMp3','batchDraft','batchSearch'];
  function persistBatch(){
    if(!B.init)return;
    const fields=Object.fromEntries(prefsIds.map(id=>{const e=$('#'+id);return [id,e.type==='checkbox'?e.checked:e.value];}));
    const entries={};for(const [id,a] of B.entries){entries[id]={mode:a.mode,range:a.range};}
    LS.set('avt_batch_prefs',JSON.stringify({fields,ids:[...B.selected],templates:[...B.templateKeys],focus:B.focus,mode:B.mode,entries}));
  }
  const sel=()=>[...B.selected].filter(id=>B.songs.some(s=>s.id===id));
  const templates=()=>[...B.templateKeys];
  const entry=id=>{if(!B.entries.has(id))B.entries.set(id,{mode:'auto',range:null,detail:null});const a=B.entries.get(id);if(a.lyrics===undefined){const lyric=LS.get('avt_batch_lyric_'+id,null);if(lyric!==null)a.lyrics=lyric;}return a;};
  const song=id=>B.songs.find(s=>s.id===id);
  const display=s=>s.artist?s.artist+' — '+s.title:s.title||s.file;
  const length=()=>clamp(Math.round(+$('#batchLength').value||30),2,600);
  const filtered=()=>{const q=$('#batchSearch').value.trim().toLowerCase();return B.songs.filter(s=>!q||[s.title,s.artist,s.file].some(t=>String(t||'').toLowerCase().includes(q)));};
  const summary=()=>{const n=sel().length,k=templates().length;
    $('#batchTotal').textContent=n+' '+plural(n,'пісня','пісні','пісень')+' · '+n*k+' '+plural(n*k,'ролик','ролики','роликів');
    $('#batchTemplateCount').textContent=k?'('+k+' вибрано)':'';
    $('#batchListInfo').textContent=filtered().length+' з '+B.songs.length+' · вибрано '+n+(B.hidden?' · вже готових: '+B.hidden:'');
    $('#batchSubmit').disabled=B.saving || !n || !k || n*k>500 || !B.init;
    $('#batchStatus').textContent=n*k>500?'За один пакет можна створити до 500 роликів.':B.queueState?.paused?'Черга призупинена. Пакет чекатиме на запуск.':'Автовибір фрагментів виконується у фоні.';persistBatch();};
  function list(){
    const rows=filtered(),host=$('#batchSongs'),f=document.createDocumentFragment();
    for(const s of rows){
      const a=entry(s.id),selected=B.selected.has(s.id),b=node('div','batch-song'+(B.focus===s.id?' active':''));
      b.dataset.id=s.id;
      b.innerHTML=`<label class="batch-select"><input type="checkbox" ${selected?'checked':''} aria-label="Вибрати ${esc(display(s))}"></label><button class="batch-songmain" type="button"><span class="batch-cover">${s.cover?`<img src="${esc(s.cover)}" alt="" loading="lazy" decoding="async">`:icon('music')}</span>
        <span><b>${esc(display(s))}</b><small>${s.duration?fmt0(s.duration):'—'} · ${s.has_lyrics?'є текст':'текст не додано'}</small></span></button><span class="batch-mode">${a.mode==='manual'?'Ручний':'Авто'}</span>`;
      b.querySelector('input').onchange=e=>{if(e.target.checked){B.selected.add(s.id);if(!B.focus)focus(s.id);}else B.selected.delete(s.id);summary();};
      b.querySelector('.batch-songmain').onclick=()=>focus(s.id);f.append(b);
    }
    host.replaceChildren(f);if(!rows.length)host.innerHTML='<div class="batch-empty">'+(B.loading?'Завантаження…':B.hidden&&!B.songs.length?'Усі доступні пісні вже мають готові ролики.':'Нічого не знайдено. Онови бібліотеку або зміни пошук.')+'</div>';summary();
  }
  function pauseAudio(){const a=$('#batchAudio');if(a){a.pause();a.removeAttribute('src');a.load();}}
  function syncInit(){
    if(B.init)return;
    if(!SG.templates||!Object.keys(SG.templates).length||!S.cfg){if(B.opened&&!B.initTimer)B.initTimer=setTimeout(()=>{B.initTimer=null;syncInit();},350);return;}
    clearTimeout(B.initTimer);B.initTimer=null;B.init=true;
    for(const [k,n] of Object.entries(SG.formats||{}))$('#batchFormat').add(new Option(typeof n==='string'?n:k,k));
    $('#batchFormat').value=SG.look.format||'vertical';
    for(const [k,n] of S.cfg.langs||[])$('#batchLang').add(new Option(n,k));
    $('#batchLang').value=$('#aLang')?.value||'';
    $('#batchQuality').value=S.quality||'fast';$('#batchVol').value=Math.round((S.volume??1)*100);
    $('#batch8d').checked=!!S.eightD;$('#batchMp3').checked=!!S.mp3;$('#batchDraft').checked=!!$('#aDraft')?.checked;
    const fields=saved.fields||{};
    for(const id of prefsIds)if(Object.hasOwn(fields,id)){const el=$('#'+id);if(el.type==='checkbox')el.checked=!!fields[id];else if(el.tagName!=='SELECT'||[...el.options].some(o=>o.value===String(fields[id])))el.value=String(fields[id]);}
    if(!Object.hasOwn(saved,'templates'))B.templateKeys.add(SG.look.template||'star');
    templateList();summary();
  }
  function templateList(){
    if(!B.init)return;
    const all=[...Object.entries(SG.templates).map(([k,v])=>[k,v.name]),...(PREFS.presets||[]).map(n=>['m:'+n,'★ '+n])];
    const available=all.filter(([k])=>!window.tplHidden||!tplHidden(k));
    const valid=new Set(available.map(([k])=>k));
    for(const k of B.templateKeys)if(!valid.has(k))B.templateKeys.delete(k);
    const t=$('#batchTemplates');t.replaceChildren();
    for(const [k,name] of available){
      const l=node('label','batch-template',`<input type="checkbox" value="${esc(k)}" ${B.templateKeys.has(k)?'checked':''}><span>${esc(name)}</span>`);
      l.querySelector('input').onchange=e=>{e.target.checked?B.templateKeys.add(k):B.templateKeys.delete(k);summary();};t.append(l);
    }
    summary();
  }
  window.addEventListener('avt-template-catalog',()=>{if(B.opened)templateList();});
  async function refresh(quiet=false){
    if(B.loading)return;B.loading=true;if(!quiet)$('#batchListInfo').textContent='Завантажую бібліотеку…';
    try{const r=await api('/api/batch/library');B.songs=r.songs||[];B.hidden=r.completed_hidden||0;
      const valid=new Set(B.songs.map(s=>s.id));
      for(const id of B.selected)if(!valid.has(id))B.selected.delete(id);
      if(B.focus&&!valid.has(B.focus)){pauseAudio();B.focus=null;B.detailsToken++;B.waveObserver?.disconnect();
        const d=$('#batchSongDetail');d.classList.add('batch-detail-empty');d.textContent='Натисни назву пісні зліва, щоб вибрати її фрагмент.';}
      B.loading=false;list();syncInit();if(B.opened&&B.focus&&song(B.focus)&&!entry(B.focus).detail&&!B.restoring){B.restoring=true;focus(B.focus).finally(()=>B.restoring=false);}
      clearTimeout(B.poll);if(r.scanning&&B.opened)B.poll=setTimeout(()=>refresh(true),1800);
    }catch(e){if(!quiet)toast(e.message,5000,true);}finally{B.loading=false;}
  }
  async function focus(id){
    pauseAudio();B.focus=id;const a=entry(id),s=song(id);if(!s)return;list();const tok=++B.detailsToken;
    if(a.detail){detail(s,a);return;}
    $('#batchSongDetail').innerHTML='<div class="hint2">Завантажую фрагмент пісні…</div>';
    try{const d=await api('/api/song/'+encodeURIComponent(id));a.detail=d;s.duration=d.duration||s.duration;
      if(!a.range){const r=d.range;a.range=r&&r.length===2&&r[1]-r[0]>=2?[+r[0],+r[1]]:[0,Math.min(length(),d.duration)];}
      if(B.focus===id&&tok===B.detailsToken)detail(s,a);
    }catch(e){if(B.focus===id&&tok===B.detailsToken)$('#batchSongDetail').textContent='Не вдалося прочитати пісню: '+e.message;}
  }
  function drawWave(a){
    const c=$('#batchWave');if(!c||!a.detail||!c.offsetWidth)return;
    const W=c.clientWidth,H=58,dr=Math.min(2,devicePixelRatio||1),D=a.detail.duration||1;
    if(c.width!==Math.round(W*dr))c.width=Math.round(W*dr);if(c.height!==Math.round(H*dr))c.height=Math.round(H*dr);
    const ctx=c.getContext('2d');ctx.setTransform(dr,0,0,dr,0,0);ctx.clearRect(0,0,W,H);
    ctx.fillStyle=WOFF();const peaks=a.detail.peaks||[];
    if(peaks.length)for(let x=0;x<W;x++){const h=Math.min(H-4,Math.max(2,Math.abs(peaks[Math.min(peaks.length-1,Math.floor(x/W*peaks.length))]||0)*(H-4)));ctx.fillRect(x,(H-h)/2,1,h);}
    if(a.mode==='manual'&&a.range){const x=a.range[0]/D*W,w=(a.range[1]-a.range[0])/D*W;ctx.fillStyle=ACCA(.25);ctx.fillRect(x,0,w,H);ctx.fillStyle=ACC();ctx.fillRect(x,0,2,H);ctx.fillRect(x+w-2,0,2,H);}
    const au=$('#batchAudio');if(au&&au.currentTime){ctx.fillStyle='#ff6b7a';ctx.fillRect(au.currentTime/D*W,0,2,H);}
  }
  function detail(s,a){
    if(!s||B.focus!==s.id)return;const d=a.detail,D=d.duration||1;
    const host=$('#batchSongDetail');host.innerHTML=`<div class="batch-detail-head"><b>${esc(display(s))}</b><span class="hint2">${fmt0(D)}</span></div>
      <div class="batch-mode-switch"><button class="b2" type="button" id="batchAuto">Автоматично — найкращий фрагмент</button><button class="b2" type="button" id="batchManual">Вручну</button></div>
      <p class="hint2" id="batchModeHint"></p><canvas id="batchWave" aria-label="Хвиля пісні — натисни для переходу"></canvas>
      <audio id="batchAudio" controls preload="none"></audio>
      <div id="batchManualFields" class="batch-range">
        <label>Початок, с <input id="batchFrom" type="number" min="0" max="${D}" step=".01"></label><button type="button" class="b2 small" id="batchFromNow">= зараз</button>
        <label>Кінець, с <input id="batchTo" type="number" min="0" max="${D}" step=".01"></label><button type="button" class="b2 small" id="batchToNow">= зараз</button>
      </div>
      <button type="button" class="b2 small" id="batchSuggest">Знайти фрагменти (приспів / куплет)</button><div id="batchSuggestions" class="batch-suggestions"></div>
      <details class="batch-lyrics"><summary>Текст пісні (необов’язково змінювати)</summary><textarea id="batchLyrics" placeholder="Якщо тексту немає, програма використає файл поруч або розпізнавання." rows="5"></textarea></details>`;
    host.classList.remove('batch-detail-empty');const audio=$('#batchAudio');audio.src=d.audio;
    const current=()=>B.focus===s.id;
    const upd=()=>{
      $('#batchAuto').classList.toggle('on',a.mode==='auto');$('#batchManual').classList.toggle('on',a.mode==='manual');
      $('#batchModeHint').textContent=a.mode==='auto'?'Програма вибере фрагмент заданої довжини за звучанням і відомим текстом.':'Вкажи точні межі; кнопки «= зараз» беруть час з аудіоплеєра.';
      $('#batchManualFields').classList.toggle('hidden',a.mode!=='manual');
      $('#batchFrom').value=(a.range||[0,Math.min(D,length())])[0];$('#batchTo').value=(a.range||[0,Math.min(D,length())])[1];
      const row=$('#batchSongs').querySelector('[data-id="'+CSS.escape(s.id)+'"] .batch-mode');if(row)row.textContent=a.mode==='manual'?'Ручний':'Авто';
      drawWave(a);summary();
    };
    const man=()=>{if(!a.range)a.range=[0,Math.min(D,length())];a.mode='manual';upd();};
    $('#batchAuto').onclick=()=>{a.mode='auto';upd();};$('#batchManual').onclick=man;
    const setField=(which,val)=>{if(!Number.isFinite(val))return;const [x,y]=a.range||[0,Math.min(D,length())];
      a.mode='manual';a.range=which===0?[Math.round(clamp(val,0,Math.max(0,y-2))*100)/100,y]:[x,Math.round(clamp(val,Math.min(D,x+2),D)*100)/100];upd();};
    $('#batchFrom').onchange=e=>setField(0,+e.target.value);$('#batchTo').onchange=e=>setField(1,+e.target.value);
    $('#batchFromNow').onclick=()=>setField(0,audio.currentTime||0);$('#batchToNow').onclick=()=>setField(1,audio.currentTime||0);
    const wave=$('#batchWave');wave.onclick=e=>{const r=wave.getBoundingClientRect();try{audio.currentTime=clamp((e.clientX-r.left)/r.width*D,0,D);}catch(_){}drawWave(a);};
    audio.ontimeupdate=()=>{if(current())drawWave(a);};
    if(B.waveObserver)B.waveObserver.disconnect();B.waveObserver=new ResizeObserver(()=>{if(current())drawWave(a);});B.waveObserver.observe(wave);
    const lyr=$('#batchLyrics');lyr.value=a.lyrics??(d.lyrics||d.lyrics_full||'');lyr.oninput=()=>{a.lyrics=lyr.value;LS.set('avt_batch_lyric_'+s.id,a.lyrics);persistBatch();};
    $('#batchSuggest').onclick=async e=>{const b=e.currentTarget;b.disabled=true;const spot=$('#batchSuggestions');spot.textContent='Аналізую пісню…';
      try{const r=await api('/api/best_starts',{song:s.id,length:Math.min(length(),D),count:3,lyrics:a.lyrics??d.lyrics});
        if(!current())return;spot.replaceChildren();for(const rg of r.ranges||[]){if(rg[1]-rg[0]<2)continue;const k=node('button','b2 small',fmt(rg[0])+' – '+fmt(rg[1]));k.type='button';k.onclick=()=>{a.range=rg.map(Number);man();try{audio.currentTime=a.range[0];}catch(_){}};spot.append(k);}
        if(!spot.children.length)spot.textContent='Немає запропонованих фрагментів. Вибери вручну.';
      }catch(x){if(current())spot.textContent=x.message;}finally{b.disabled=false;}};
    upd();
  }
  $('#batchSearch').oninput=list;
  $('#batchSelectAll').onclick=()=>{filtered().forEach(s=>B.selected.add(s.id));list();if(!B.focus&&filtered().length)focus(filtered()[0].id);};
  $('#batchClear').onclick=()=>{B.selected.clear();list();};
  $('#batchReload').onclick=()=>refresh();
  $('#batchLength').onchange=()=>{$('#batchLength').value=length();summary();};
  $('#batchSubmit').onclick=async()=>{
    if(B.saving)return;const ids=sel(),tpls=templates();if(!ids.length||!tpls.length)return;const items=[];
    for(const id of ids){const a=entry(id),o={id,mode:a.mode,length:length()};
      if(a.mode==='manual'){if(!a.range||a.range[1]-a.range[0]<2){toast('Перевір фрагмент: '+display(song(id)),5000,true);focus(id);return;}o.range=a.range.map(Number);}
      if(a.lyrics!==undefined)o.lyrics=a.lyrics;items.push(o);
    }
    const base={...lyricBody(),lyric:{...SG.look,format:$('#batchFormat').value},format:$('#batchFormat').value,
      quality:$('#batchQuality').value,language:$('#batchLang').value,volume:clamp(Number($('#batchVol').value),0,300)/100,
      eight_d:$('#batch8d').checked,mp3:$('#batchMp3').checked,draft:$('#batchDraft').checked};
    const chosen=tpls.map(t=>t===(SG.look.template||'star')?null:t);
    B.saving=true;summary();pauseAudio();
    try{const r=await api('/api/queue/batch',{songs:items,req:base,templates:chosen,length:length()});
      toast('Пакет: '+r.songs+' пісень · '+r.added+' роликів.',5000);B.selected.clear();list();switchMode('queue');}
    catch(e){toast(e.message,6000,true);await refresh(true);}finally{B.saving=false;summary();}
  };
  function switchMode(mode){
    B.mode=mode;sec.classList.toggle('batch-preparing',mode==='prepare');panel.classList.toggle('hidden',mode!=='prepare');queue.classList.toggle('hidden',mode==='prepare');
    $('#batchPrepare').classList.toggle('accent',mode==='prepare');$('#batchQueue').classList.toggle('accent',mode==='queue');
    if(mode==='prepare'){B.opened=true;syncInit();templateList();refresh();if(B.focus&&song(B.focus)&&entry(B.focus).detail)detail(song(B.focus),entry(B.focus));}
    else{B.opened=false;clearTimeout(B.poll);pauseAudio();loadQueue();}persistBatch();
  }
  panel.addEventListener('change',persistBatch);
  $('#batchPrepare').onclick=()=>switchMode('prepare');$('#batchQueue').onclick=()=>switchMode('queue');
  const oldShow=show;show=function(id,...args){const r=oldShow(id,...args);
    if(id==='secQueue'&&sec.classList.contains('on'))switchMode(B.mode);
    else if(!sec.classList.contains('on')){B.opened=false;clearTimeout(B.poll);pauseAudio();}return r;};
  const oldQueue=renderQueue;renderQueue=function(r,...args){const v=oldQueue(r,...args);
    const done=(r.items||[]).filter(i=>i.status==='done').map(i=>i.id).join(',');
    if(B.opened&&B.lastDone!==undefined&&B.lastDone!==done)refresh(true);
    B.lastDone=done;B.queueState=r;
    const count=(r.items||[]).filter(i=>i.status==='waiting'||i.status==='running').length;$('#batchQueueCount').textContent=count?'('+count+')':'';summary();return v;};
  const ready=$('#secReady');
  if(ready){
    const rt=node('div','review-tabs',`<button class="b2" data-review="start">${icon('play')} Початок <span></span></button><button class="b2" data-review="unpub">${icon('upload')} Не викладено <span></span></button><button class="b2" data-review="pub">${icon('check')} Викладено <span></span></button><button class="b2" data-review="all">${icon('film')} Усі <span></span></button>`);
    ready.querySelector('.tbar').after(rt);
    rt.querySelectorAll('button[data-review]:not([data-review="all"])').forEach(b=>b.title='Перетягни сюди ролик, щоб змінити його вкладку');
    if(LS.get('avt_review_v1')!=='1'){LS.set('avt_review_v1','1');RF='start';LS.set('avt_rfilter','start');setSeg('rFilt','start');}
    rt.onclick=e=>{const b=e.target.closest('[data-review]');if(!b)return;
      const f=$('#rTpl'),m=$('#rFmt');if(f)f.value='';if(m)m.value='';$('#rSearch').value='';if(f)f.dispatchEvent(new Event('change'));
      $('#rFilt button[data-v="'+b.dataset.review+'"]')?.click();
    };
    const sync=()=>{const counts={start:OUTS.filter(o=>o.review_state==='start'&&!o.published).length,unpub:OUTS.filter(o=>o.review_state!=='start'&&!o.published).length,pub:OUTS.filter(o=>!!o.published).length,all:OUTS.length};
      rt.querySelectorAll('button').forEach(b=>{const k=b.dataset.review;b.classList.toggle('on',RF===k);b.setAttribute('aria-pressed',String(RF===k));b.querySelector('span').textContent=counts[k];});};
    function songDoneButton(o){
      const b=node('button','b2 small output-song-done','♫ У готове');b.type='button';b.dataset.songDone='';
      b.title='Перенести використану пісню «'+o.song_name+'» до «Готове»';b.setAttribute('aria-label','Пісню в Готове');
      return b;
    }
    const isDone=o=>[...(SG.done||[]),...(SG.gone||[])].some(x=>x.id===o.song_id);
    function decorateSongs(){
      if(RF!=='unpub')return;
      const by=new Map(OUTS.map(o=>[o.path,o]));
      for(const row of ready.querySelectorAll('.rc[data-path],.xtr[data-path]')){
        const o=by.get(row.dataset.path);if(!o?.song_id)continue;
        const container=row.classList.contains('xtr')?row.querySelector('.xra'):row;if(!container)continue;
        let b=container.querySelector('[data-song-done]');
        if(!b){b=songDoneButton(o);container.appendChild(b);}
        const done=isDone(o);b.disabled=done||document.body.classList.contains('rselm');
        b.textContent=row.classList.contains('xtr')?(done?'✓':'♫✓'):(done?'✓ Пісня готова':'♫ У готове');
        b.title=done?'Пісня вже у «Готове»':'Перенести пісню «'+o.song_name+'» до «Готове»';
      }
    }
    ready.addEventListener('click',async e=>{
      const b=e.target.closest('[data-song-done]');if(!b)return;
      e.stopPropagation();e.preventDefault();if(b.disabled)return;
      const row=b.closest('[data-path]'),o=OUTS.find(x=>x.path===row?.dataset.path);
      if(!o||RF!=='unpub')return;
      b.disabled=true;
      try{
        if(SG.sel===o.song_id&&typeof lyrDirty==='function'&&lyrDirty())await saveLyrics(true);
        const r=await api('/api/outputs/song_done',{path:o.path});
        SG.lib=r.songs;doneSet(r);
        if(SG.sel===o.song_id){$('#audio').pause();SG.sel=null;$('#sgD').classList.add('hidden');$('#sgEmpty')?.classList.remove('hidden');}
        renderSongs();decorateSongs();toast(r.already?'Пісня вже у «Готове»':'Пісню перенесено до «Готове»');
      }catch(x){b.disabled=false;toast(x.message,5000,true);}
    },true);
    const oldOut=renderOutputs;renderOutputs=function(...args){const r=oldOut(...args);sync();decorateSongs();return r;};
    const table=$('#xTable');if(table)new MutationObserver(()=>{if(RF==='unpub')decorateSongs();}).observe(table,{childList:true});
    sync();decorateSongs();
  }
  if(sec.classList.contains('on'))switchMode('prepare');
})();
