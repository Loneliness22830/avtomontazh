/* Studio workspace. This layer composes the existing controller and DOM nodes,
   rather than reimplementing the render/export engine or serialisation. */
(() => {
  'use strict';
  const H = document.documentElement;
  const section = $('#sResult'), res = section?.querySelector('.res');
  const player = res?.querySelector('.player'), inspector = res?.querySelector('.side');
  const dock = $('#tlDock'), video = $('#video'), canvas = $('#tlCanvas');
  if (!res || !player || !inspector || !dock || !video || !canvas) return;
  const $e = (tag, cls, html) => {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (html) el.innerHTML = html;
    return el;
  };
  const move = (parent, ...nodes) => { nodes.filter(Boolean).forEach(el => parent.appendChild(el)); };
  const active = () => section.classList.contains('on') && !document.hidden;
  // Keep the same navigation targets; distinguish production from maintenance.
  const nav = $('.nav');
  if (nav) {
    const group = (name, ids) => {
      const elements = ids.map(id => nav.querySelector(`[data-sec="${id}"]`)).filter(Boolean);
      if (!elements.length) return;
      const label = $e('div', 'navgrp studio-navlabel', name);
      elements[0].before(label);
      let anchor = label;
      elements.forEach(el => { anchor.after(el); anchor = el; });
    };
    // Reuse the labels that the original navigation fixes up on initialisation.
    nav.querySelectorAll(':scope > .navgrp').forEach(el => el.classList.add('studio-hidden-legacy'));
    group('Робочий простір', ['secHome','secSongs','sInput']);
    group('Виробництво', ['secQueue','secReady']);
    group('Система', ['secSettings','secHelp']);
    nav.querySelectorAll('.navi[data-sec]').forEach(el => {
      const label = el.querySelector('.nl')?.textContent?.trim();
      if (label) { el.setAttribute('aria-label', label); if (!el.title) el.title = label; }
    });
  }
  const settingsLinks = $('.setlinks');
  if (settingsLinks) {
    // Actual hierarchy is changed (not only colour); existing pages/search and
    // their per-setting handlers stay in the original controller.
    const groups = [
      ['Створення роликів', ['video','asr','sets']],
      ['Робоче середовище', ['look','keys','files']],
      ['Обслуговування', ['mem','copy','app']]
    ];
    for (const [label, keys] of groups) {
      settingsLinks.append($e('div','studio-settings-label', label));
      for (const key of keys) {
        const button = settingsLinks.querySelector(`[data-pg="${key}"]`);
        if (button) settingsLinks.append(button);
      }
    }
  }

  // Skin keys are retained for compatibility. Previews now represent the new
  // surface and the chosen accent instead of the old removed decorations.
  for (const b of $$('#stTheme button[data-v]')) {
    const k=b.dataset.v, sk=SKINS[k], light=(sk?sk.base:k)==='light';
    const colors=light?['#e9ebf0','#f3f4f7','#ffffff','#d5d9e2']:['#15171d','#101116','#191b23','#303441'];
    const ac=sk?.ac||(light?'#3557ec':'#4d6fff'), [navBg,bg,panel,border]=colors;
    const preview=b.querySelector('i'); if(preview)preview.innerHTML=`<svg viewBox="0 0 132 66" aria-hidden="true">
      <rect width="132" height="66" fill="${bg}"/><rect width="26" height="66" fill="${navBg}"/><rect x="4" y="5" width="18" height="8" rx="2" fill="${ac}"/>
      <rect x="4" y="20" width="18" height="5" rx="2" fill="${border}"/><rect x="4" y="30" width="18" height="5" rx="2" fill="${border}"/>
      <rect x="31" y="5" width="96" height="7" rx="2" fill="${panel}"/><rect x="31" y="17" width="60" height="30" rx="3" fill="${panel}" stroke="${border}"/>
      <rect x="95" y="17" width="32" height="30" rx="3" fill="${panel}" stroke="${border}"/><rect x="56" y="20" width="12" height="24" rx="2" fill="${ac}"/>
      <rect x="31" y="51" width="96" height="11" rx="2" fill="${panel}" stroke="${border}"/><rect x="36" y="54" width="34" height="5" rx="1" fill="${ac}"/><rect x="73" y="54" width="48" height="5" rx="1" fill="${border}"/></svg>`;
  }

  // Top-level project actions and save controls, moved rather than cloned.
  const header = $e('header','studio-edhead');
  const title = $e('div','studio-edtitle',
    '<div class="studio-project"><b id="studioProjectTitle">Редактор</b><small id="studioProjectMeta">Монтаж і синхронізація</small></div>');
  const actions = $e('div','studio-headtools');
  const focusButton = $e('button','btn','Інспектор');
  focusButton.type = 'button'; focusButton.id = 'studioInspectorToggle';
  focusButton.title = 'Сховати / показати панель редагування';
  focusButton.setAttribute('aria-controls', 'studioInspector'); focusButton.setAttribute('aria-pressed','true'); focusButton.classList.add('on');
  const oldHeader = player.querySelector(':scope > .row:first-child');
  if (oldHeader) {
    const back = Array.from(oldHeader.querySelectorAll('button')).filter(el => ['btnToBatch','btnToSongs','btnNew2'].includes(el.id));
    back.forEach(el => { el.classList.add('studio-back'); title.prepend(el); });
    oldHeader.classList.add('studio-hidden-legacy');
  }
  const apply = inspector.querySelector('.apply');
  actions.append(focusButton); header.append(title, actions);
  if (apply) header.append(apply);
  res.prepend(header);
  inspector.id = 'studioInspector';
  const insHeader = $e('div','studio-inshead','<b>Інспектор</b><span id="studioSelection">Текст і параметри</span>');
  inspector.prepend(insHeader);
  // Existing transcript search, timing controls and undo history remain live.
  const ph = $('#phList');
  const phInfo = $e('div','studio-transcript-head','<span id="studioPhraseCount">Фрази</span><button type="button" class="btn" id="studioCurrentPhrase" title="Перейти до фрази біля поточного часу">До поточної</button>');
  const tools = $('#edTools');
  if (tools) {
    const details = $e('details','studio-text-tools','<summary>Інструменти тексту <span id="studioWarnings"></span></summary>');
    tools.before(details); details.append(tools); details.before(phInfo);
  } else ph.before(phInfo);
  const tabNames = {tText:'Фрази',tMotion:'Анімації',tLook:'Вигляд',tLyric:'Вигляд',tSound:'Звук'};

  inspector.querySelectorAll('.tabs button').forEach(b => { if (tabNames[b.dataset.t]) b.textContent = tabNames[b.dataset.t]; });
  $('#phFind')?.setAttribute('aria-label','Пошук у тексті ролика');
  const focusSummary = $e('div','studio-selected');
  focusSummary.innerHTML='<div class="studio-selected-top"><span>ВИБРАНА ФРАЗА</span><b id="studioSelTime">—</b></div><strong id="studioSelText">Вибери фразу на шкалі</strong>';
  insHeader.after(focusSummary);
  const motionPane = $('#tMotion'), options=[['auto','Як у шаблоні'],['none','Без переходу'],['fade','Плавне проявлення'],['blur','Через розмиття'],['zoom','Масштабування']];
  const motionSides=[['enter','Поява','Від початку фрази','#5ce1bd'],['exit','Зникнення','До кінця фрази','#ffad83']];
  motionPane.innerHTML='<div class="studio-insintro"><b>Переходи тексту</b><span>Окремо для вибраної фрази, без зміни часу слів.</span></div><div id="studioMotionEmpty" class="studio-ins-empty">Натисни фразу на шкалі часу, щоб налаштувати перехід.</div><div id="studioMotionBody"></div>';
  const motionBody=$('#studioMotionBody'), moSelect={};
  const demoBox=$e('div','studio-motion-demo','<small>Приклад переходу</small><span>Текст</span>');
  for(const [side,label,description,color] of motionSides){
    const card=$e('section','studio-motion-card');
    card.style.setProperty('--phase',color);
    card.innerHTML=`<header><i></i><div><b>${label}</b><small>${description}</small></div><button type="button" class="btn" data-preview>▶ Приклад</button></header>
      <label class="studio-motion-label" for="studioMotion_${side}">Ефект</label><select id="studioMotion_${side}" aria-label="Ефект: ${label}">${options.map(([v,t])=>'<option value="'+v+'">'+(side==='exit'&&v==='fade'?'Плавне згасання':t)+'</option>').join('')}</select>
      <div class="studio-motion-duration"><label for="studioMotionMs_${side}">Час</label><div><input type="number" id="studioMotionMs_${side}" aria-label="Тривалість: ${label}, мілісекунди" min="50" max="1500" step="50" value="300"><span>мс</span></div><button type="button" class="btn studio-apply-motion" data-all>До всіх фраз</button></div>`;
    motionBody.append(card);
    const sel=card.querySelector('select'), ms=card.querySelector('input'), demo=demoBox.querySelector('span');
    moSelect[side]={card,sel,ms,demo,anim:null};
    const change=()=>motionUpdate(side,false);
    sel.onchange=change;ms.onchange=change;
    card.querySelector('[data-all]').onclick=()=>motionUpdate(side,true);
    card.querySelector('[data-preview]').onclick=()=>motionDemo(side);
  }
  motionBody.append(demoBox);
  motionBody.insertAdjacentHTML('beforeend','<div class="studio-insintro small"><span>Кольорові смужки на шкалі показують тривалість переходів. Короткі фрази автоматично обмежують їх, щоб текст встиг читатися.</span></div>');
  function motionKind(p,side){const k=p?.motion?.[side];return options.some(o=>o[0]===k)?k:'auto';}
  function motionRefresh(){
    const p=S.phrases?.[S.selPh];
    $('#studioMotionEmpty').classList.toggle('hidden',!!p);motionBody.classList.toggle('hidden',!p);
    if(!p)return;
    for(const [side] of motionSides){
      const c=moSelect[side],kind=motionKind(p,side);
      c.sel.value=kind;c.ms.value=String(Math.min(1500,Math.max(50,+p.motion?.[side+'_ms']||300)));
      c.ms.disabled=['auto','none'].includes(kind);
      const actual=Math.min(+c.ms.value,Math.max(0,Math.floor(Math.round((p.end-p.start)*1000)/3)));
      c.ms.title=c.ms.disabled?'Тривалість не потрібна':actual<+c.ms.value?'У цій короткій фразі фактично '+actual+' мс':'Тривалість переходу в мілісекундах';
      c.card.querySelector('[data-all]').disabled=(S.phrases?.length||0)<2;
      c.card.querySelector('[data-preview]').disabled=['auto','none'].includes(kind);
      c.card.querySelector('[data-preview]').title=kind==='auto'?'Працює вбудована анімація шаблону':kind==='none'?'Текст переходить без окремої анімації':'Показати короткий приклад ефекту';
    }
  }
  function motionUpdate(side, all){
    const p=S.phrases?.[S.selPh];if(!p)return;
    const c=moSelect[side],kind=c.sel.value,ms=Math.min(1500,Math.max(50,Math.round(+c.ms.value||300)));
    let changed=false;
    for(const ph of all?S.phrases:[p]){
      const prev=JSON.stringify(ph.motion||{}),m={...ph.motion};
      if(kind==='auto')delete m[side];else m[side]=kind;
      if(kind==='auto'||kind==='none')delete m[side+'_ms'];else m[side+'_ms']=ms;
      if(Object.keys(m).length)ph.motion=m;else delete ph.motion;
      changed ||= prev!==JSON.stringify(ph.motion||{});
    }
    if(changed){
      // Each explicit setting or bulk operation is a separate undo step.
      HIST.t=0;setDirty(true);renderPhrases();schedFrame(p);
      if(all)toast((side==='enter'?'Поява':'Зникнення')+' застосовано до '+S.phrases.length+' фраз');
    }else motionRefresh();
  }
  function motionDemo(side){
    const c=moSelect[side],kind=c.sel.value,p=S.phrases?.[S.selPh];if(!p||!['fade','blur','zoom'].includes(kind))return;
    const ms=Math.min(+c.ms.value||300,Math.max(50,(p.end-p.start)*1000/3));
    const hidden={opacity:0,filter:kind==='blur'?'blur(9px)':'blur(0px)',transform:kind==='zoom'?'scale(.68)':'scale(1)'};
    const shown={opacity:1,filter:'blur(0px)',transform:'scale(1)'};
    for(const v of Object.values(moSelect))v.anim?.cancel();
    demoBox.querySelector('small').textContent=side==='enter'?'Приклад появи':'Приклад зникнення';
    demoBox.scrollIntoView({block:'nearest',behavior:'instant'});
    c.anim=c.demo.animate(side==='enter'?[hidden,shown]:[shown,hidden],{duration:Math.round(ms),easing:'linear',fill:'none'});
  }
  function openMotion(){
    if(res.classList.contains('studio-preview-only'))showInspector(true);
    inspector.querySelector('[data-t=tMotion]')?.click();
    motionRefresh();
  }
  // Group the original controls without replacing handlers or rebuilding them
  // on selection. The existing setting renderer still owns every value.
  const groupOpen=new Map();
  function makeGroup(title,subtitle,items,open=true){
    const d=$e('details','studio-ins-group');
    d.open=groupOpen.has(title)?groupOpen.get(title):open;
    d.innerHTML=`<summary><span><b>${title}</b><small>${subtitle}</small></span><i aria-hidden="true"></i></summary><div class="studio-ins-group-body"></div>`;
    d.addEventListener('toggle',()=>{if(d.isConnected)groupOpen.set(title,d.open);});
    d.lastElementChild.append(...items);return d;
  }
  function groupStatic(pane,spec){
    const used=new Set(),groups=[];
    for(const [title,desc,selectors,open] of spec){
      const nodes=selectors.flatMap(x=>[...pane.querySelectorAll(x)]).map(el=>el.matches('.f,.sec,.hint,button')?el:(el.closest('.f')||el)).filter(el=>el.parentElement===pane&&!used.has(el));
      nodes.forEach(el=>used.add(el));if(nodes.length)groups.push(makeGroup(title,desc,nodes,open));
    }
    const rest=[...pane.children].filter(el=>!used.has(el));
    if(rest.length)groups.push(makeGroup('Інше','Додаткові параметри',rest,false));
    pane.replaceChildren(...groups);
  }
  groupStatic($('#tLook'),[
    ['Типографіка','Шрифт, розмір і розташування',['#stFont','#stSize','#stPos','#stSpace','#stUpper'],true],
    ['Колір і світіння','Палітра та обведення',['#stGlow','#stGlowS','.colors'],true],
    ['Рух слів','Загальний стиль на весь ролик',['#stAnim'],false],
    ['Водяний знак','Підпис і видимість',['#stWmOn','#stWmText','#stWmOp','#stWmSize','#btnMakeDefault','.sec'],false]
  ]);
  groupStatic($('#tSound'),[
    ['Звук','Гучність і просторовий ефект',['#stVol','#stEightD','#st8d'],true],
    ['Додаткові версії','Окреме аудіо і варіанти швидкості',['#stMp3','#stV_slowed','#stV_spedup'],false],
    ['Файли ролика','Відкрити результати',['.sec','#fileList',':scope > .hint'],true]
  ]);
  function groupLyricOptions(){
    const box=$('#eOpts');
    if(!box)return;
    const buckets=[
      ['Текст і шрифти','Розмір, регістр, розкладка та слова',true,[]],
      ['Фон і переходи','Фото, відео, кольори та перемикання',true,[]],
      ['Ефекти відео','Рух, фактура, стікери та декоративні ефекти',false,[]],
      ['Логотип і підпис','Зірка, швидкість обертання, назва та логотип',false,[]],
      ['Інші параметри','Додаткові налаштування шаблону',false,[]]
    ];
    for(const row of [...box.children]){
      const label=(row.querySelector('span')?.textContent||row.textContent||'').trim().toLowerCase();
      const j=/логотип|зірк|підпис|напис|водян/.test(label)?3:/фон|обкладин|колір теми|градієнт|затемнен|перехід між/.test(label)||row.classList.contains('bgopt')?1:/шрифт|слово|слів|літер|розмір текст|висота текст|розкладк|текст|караоке|рядок|підсвіт/.test(label)?0:/стікер|ефект|мерехт|потерт|крапл|відлун|прогрес|зерно|плівк|заставк|рух|віньєт|іскр/.test(label)?2:4;
      buckets[j][3].push(row);
    }
    box.replaceChildren(...buckets.filter(b=>b[3].length).map(([t,d,o,n])=>makeGroup(t,d,n,o)));
  }
  const lyricPane=$('#tLyric'), tpl=$('#eTpl'), themes=$('#eThemes'), opts=$('#eOpts');
  if(lyricPane){const pre=$e('div','studio-insintro');pre.innerHTML='<b>Стиль усього ролика</b><span>Зміни видно у перегляді. Окремі переходи фраз — у вкладці «Анімації».</span>';
    lyricPane.replaceChildren(pre,makeGroup('Шаблон','Композиція і типографіка',[tpl],false),makeGroup('Кольори','Палітра ролика',[themes],false),opts);}
  const oldFillLyric=fillLyricPane;
  fillLyricPane=function(...a){const r=oldFillLyric(...a);groupLyricOptions();
    const selectedTemplate=tpl.querySelector('button.on'),selectedTheme=themes.querySelector('.on');
    tpl.closest('.studio-ins-group').querySelector('summary small').textContent=selectedTemplate?.textContent||'Вибрати шаблон';
    themes.closest('.studio-ins-group').querySelector('summary small').textContent=selectedTheme?.textContent?.trim()||'Вибрати палітру';
    return r;};
  // Timeline context action: no interference with left-button trim handles.
  canvas.addEventListener('contextmenu',e=>{
    if(!S.cur)return;const hit=tlHit(e);if(hit.kind!=='p')return;
    e.preventDefault();selectPhrase(hit.i,-1);openMotion();
  });


  // Dedicated viewer, keeping the actual video, live overlay, safe zones and
  // render progress within the original #vwrap.
  const monitor = $e('div','studio-monitor-head','<strong>Перегляд</strong><span class="sp"></span><span id="studioFormat">—</span>');
  const vseg = $('#verSeg'); if (vseg) monitor.append(vseg);
  const full = $e('button','btn','⛶'); full.type='button'; full.id='studioFullscreen'; full.title='Повноекранний перегляд'; full.setAttribute('aria-label',full.title); monitor.append(full);
  const stage = $e('div','studio-stage');
  move(stage, $('#vwrap'), $('#qcBox'));
  const transport = $e('div','studio-transport', `
    <div class="studio-playback">
      <button id="studioPrev" class="btn" type="button" title="На 1 секунду назад" aria-label="На 1 секунду назад">−1с</button>
      <button id="studioPlay" class="btn primary" type="button" title="Відтворити / пауза (Пробіл)" aria-label="Відтворити">${ICON_PLAY}</button>
      <button id="studioNext" class="btn" type="button" title="На 1 секунду вперед" aria-label="На 1 секунду вперед">+1с</button>
      <button id="studioMute" class="btn" type="button" title="Звук перегляду" aria-label="Вимкнути звук" aria-pressed="false">🔊</button>
      <input id="studioVolume" type="range" min="0" max="1" step=".05" value="1" aria-label="Гучність перегляду" title="Гучність лише перегляду">
    </div>
    <input id="studioSeek" type="range" min="0" max="1" step=".01" value="0" aria-label="Позиція відтворення">
    <span class="studio-clock"><span id="studioTime">00:00.0</span><small> / <span id="studioDuration">00:00.0</span></small></span>`);
  // All original player actions with live children remain reachable. The
  // original path and title are kept in the DOM for the old controller.
  const leftovers = Array.from(player.children).filter(el => el!==oldHeader && !el.classList.contains('studio-hidden-legacy'));
  for (const el of leftovers) {
    if (el.id==='outPath' || el.classList.contains('path')) { el.classList.add('studio-hidden-legacy'); continue; }
    if (el.classList.contains('row')) {
      for (const action of [...el.children]) {
        if (action.matches('button,select,.seg,.edt') && (action.textContent.trim() || action.children.length)) monitor.appendChild(action);
      }
      el.classList.add('studio-hidden-legacy');
    }
  }
  player.prepend(monitor,stage,transport);
  video.controls = false; video.preload = 'metadata';
  full.onclick = () => {
    const target = $('#vwrap'); if (!target) return;
    if (document.fullscreenElement) { document.exitFullscreen?.().catch(()=>{}); return; }
    // Native host has its own video full-screen action; standard browser API
    // works in both WebView2 and fallback windows.
    if (target.requestFullscreen) target.requestFullscreen().catch(() => toast('Повноекранний режим недоступний'));
  };

  // Timeline occupies the entire workspace and can be resized without
  // rebuilding the editing state. The actual canvas and minimap are retained.
  const timelineHeader = $e('div','studio-tlhead',
    '<b>Шкала часу</b><span id="studioTimelineInfo">Фрази та слова</span><span class="sp"></span><span class="studio-legend"><span>Фрази</span><span>Слова</span></span>');
  const motionJump=$e('button','btn studio-motion-jump','◈ Анімації фрази');
  motionJump.id='studioMotionJump';motionJump.type='button';motionJump.title='Вибери фразу на шкалі або натисни її правою кнопкою';
  motionJump.onclick=openMotion;timelineHeader.insertBefore(motionJump,timelineHeader.querySelector('.studio-legend'));
  dock.prepend(timelineHeader);
  const scroll = $e('div','studio-tl-scroll');
  canvas.before(scroll); scroll.append(canvas);
  const vgrip = $e('div','studio-vgrip'), hgrip = $e('div','studio-hgrip');
  res.append(vgrip,hgrip);
  function readSize(key) { const n = Number(LS.get(key)); return Number.isFinite(n) && n>0 ? n : null; }
  let paneWidth = readSize('avt_studio_inspector'), timelineHeight = readSize('avt_studio_timeline');
  function limitPane(v) { const w=res.clientWidth || 1000; return Math.round(clamp(v,Math.min(260,w*.43),Math.max(260,Math.min(560,w*.58)))); }
  function limitTimeline(v) { const h=res.clientHeight || 700; return Math.round(clamp(v,Math.min(150,h*.31),Math.max(150,Math.min(440,h*.56)))); }
  function sizes() {
    if (paneWidth) res.style.setProperty('--studio-inspector',limitPane(paneWidth)+'px');
    if (timelineHeight) res.style.setProperty('--studio-timeline',limitTimeline(timelineHeight)+'px');
  }
  const resize = (handle, vertical, name) => {
    handle.tabIndex=0; handle.setAttribute('role','separator'); handle.setAttribute('aria-orientation',vertical?'vertical':'horizontal');
    handle.setAttribute('aria-label', name); handle.title=name+'; тягни або використовуй стрілки';
    let drag=null, frame=0;
    const set = val => {
      if (vertical) paneWidth=limitPane(val); else timelineHeight=limitTimeline(val);
      sizes();
      handle.setAttribute('aria-valuenow',String(vertical?paneWidth:timelineHeight));
      if (!frame) frame=requestAnimationFrame(()=>{frame=0;TL.w=0;TL.bw=0;drawTL();});
    };
    const save = () => {
      const val=vertical?paneWidth:timelineHeight;
      if (val) LS.set(vertical?'avt_studio_inspector':'avt_studio_timeline',String(val));
    };
    handle.addEventListener('pointerdown', e=>{
      if(e.button!==0)return;
      e.preventDefault(); handle.setPointerCapture(e.pointerId);
      drag={pos:vertical?e.clientX:e.clientY,size:vertical?inspector.offsetWidth:dock.offsetHeight};
      H.classList.add('studio-resizing');
    });
    handle.addEventListener('pointermove',e=>{if(drag)set(drag.size+drag.pos-(vertical?e.clientX:e.clientY));});
    function end(){if(!drag)return;drag=null;H.classList.remove('studio-resizing');save();}
    for (const event of ['pointerup','pointercancel','lostpointercapture']) handle.addEventListener(event,end);
    handle.addEventListener('keydown',e=>{
      if (vertical? !['ArrowLeft','ArrowRight'].includes(e.key):!['ArrowUp','ArrowDown'].includes(e.key))return;
      e.preventDefault();e.stopPropagation();
      set((vertical?inspector.offsetWidth:dock.offsetHeight)+(['ArrowLeft','ArrowUp'].includes(e.key)?20:-20));save();
    });
    handle.addEventListener('dblclick',()=>{if(vertical){paneWidth=null;res.style.removeProperty('--studio-inspector');LS.set('avt_studio_inspector','');}else{timelineHeight=null;res.style.removeProperty('--studio-timeline');LS.set('avt_studio_timeline','');}TL.w=0;drawTL();});
  };
  resize(vgrip,true,'Ширина інспектора'); resize(hgrip,false,'Висота шкали часу');
  function showInspector(on) {
    res.classList.toggle('studio-preview-only',!on);
    focusButton.setAttribute('aria-pressed',String(on)); focusButton.classList.toggle('on',on);
    inspector.inert=!on; vgrip.inert=!on;
    requestAnimationFrame(()=>{TL.w=0;TL.bw=0;drawTL();});
  }
  focusButton.onclick=()=>showInspector(res.classList.contains('studio-preview-only'));
  // User can return to the full workspace from any project. No focus trapping.
  let requestedSeek=null, seekFrame=0;
  const seek=$('#studioSeek');
  function timeText(t) { const n=Math.max(0,Math.round((Number(t)||0)*10));return String(Math.floor(n/600)).padStart(2,'0')+':'+((n%600)/10).toFixed(1).padStart(4,'0'); }
  function setTime(t) { if(!S.cur)return;try{video.currentTime=clamp(t,0,Math.max(0,dur()));}catch(_){return;}TL.lastT=-1;drawTL(); }
  seek.addEventListener('input',()=>{requestedSeek=+seek.value;if(!seekFrame)seekFrame=requestAnimationFrame(()=>{seekFrame=0;if(requestedSeek!=null){setTime(requestedSeek);requestedSeek=null;}});});
  $('#studioPrev').onclick=()=>setTime((video.currentTime||0)-1);
  $('#studioNext').onclick=()=>setTime((video.currentTime||0)+1);
  $('#studioPlay').onclick=()=>{if(!S.cur)return;if(video.paused){if(video.ended||video.currentTime>=dur()-.05)video.currentTime=0;video.play().catch(()=>toast('Не вдалося відтворити відео'));}else video.pause();};
  $('#studioMute').onclick=()=>{video.muted=!video.muted;syncTransport(true);};
  $('#studioVolume').oninput=e=>{video.volume=+e.target.value;if(video.muted&&video.volume>0)video.muted=false;LS.set('avt_pvol',String(video.volume));syncTransport(true);};
  // Prevent the old document-wide Space handler from also activating a
  // focused new transport button; leave native Enter/Space activation intact.
  for(const b of [...transport.querySelectorAll('button'),focusButton,full]) b.addEventListener('keydown',e=>{if(e.code==='Space'||e.key==='Enter')e.stopPropagation();});
  let lastClock=-Infinity, lastPlay=null, lastMuted=null;
  function syncTransport(force=false) {
    const now=performance.now(); if(!force&&now-lastClock<80)return; lastClock=now;
    const d=S.cur?Math.max(0,dur()||0):0,t=video.currentTime||0;
    if(+seek.max!==Math.max(.01,d))seek.max=String(Math.max(.01,d));
    if(requestedSeek==null)seek.value=String(Math.min(t,d));
    $('#studioTime').textContent=timeText(t);$('#studioDuration').textContent=timeText(d);
    seek.setAttribute('aria-valuetext',timeText(t)+' з '+timeText(d));
    const b=$('#studioPlay'),m=$('#studioMute');$('#studioVolume').value=String(video.volume);
    if(lastPlay!==video.paused){lastPlay=video.paused;b.innerHTML=video.paused?ICON_PLAY:ICON_PAUSE;b.setAttribute('aria-label',video.paused?'Відтворити':'Пауза');}
    if(lastMuted!==video.muted){lastMuted=video.muted;m.innerHTML=video.muted?'🔇':'🔊';m.setAttribute('aria-pressed',String(video.muted));m.setAttribute('aria-label',video.muted?'Увімкнути звук':'Вимкнути звук');}
  }
  const info=()=> {
    const p=S.phrases?.[S.selPh], count=S.phrases?.length||0;
    $('#studioPhraseCount').textContent=count+' '+plural(count,'фраза','фрази','фраз');
    $('#studioSelection').textContent=p?`Фраза ${S.selPh+1} / ${count}`:'Немає вибраної фрази';
    $('#studioSelText').textContent=p?p.words.map(w=>w.text.trim()).filter(Boolean).join(' ')||'Порожня фраза':'Вибери фразу на шкалі';
    $('#studioSelTime').textContent=p?fmt(p.start)+' – '+fmt(p.end):'—';
    motionRefresh();
    $('#studioTimelineInfo').textContent=p?`${p.words.length} сл. · ${fmt(p.start)} – ${fmt(p.end)}`:'Фрази та слова';
    $('#studioCurrentPhrase').disabled=!count;
    const warnings=$('#studioWarnings');
    if(warnings){const n=(S.phrases||[]).reduce((total,p)=>total+p.words.filter(w=>w.miss||(w.p!=null&&w.p<.5)).length,0);warnings.textContent=n?'⚠ '+n:'';}
  };
  $('#studioCurrentPhrase').onclick=()=>{
    const t=video.currentTime||0, phrases=S.phrases||[];
    if(!phrases.length)return;
    let i=phrases.findIndex(p=>t>=p.start&&t<p.end);
    if(i<0)i=phrases.reduce((best,p,j)=>Math.abs(p.start-t)<Math.abs(phrases[best].start-t)?j:best,0);
    inspector.querySelector('[data-t=tText]')?.click();
    const f=$('#phFind');if(f&&f.value){f.value='';f.dispatchEvent(new Event('input'));}
    selectPhrase(i,-1);
    ph.querySelector(`[data-i="${i}"]`)?.scrollIntoView({block:'nearest'});
  };
  function projectInfo(){
    const it=S.cur;if(!it)return;
    $('#studioProjectTitle').textContent=it.title||it.song_name||'Редагування ролика';
    $('#studioProjectMeta').textContent=(it.kind==='lyric'?'Ліричне відео':'Монтаж на відео')+' · '+fmt0(it.duration||0);
    const p=it.path||''; $('#studioProjectTitle').title=p;
    const w=video.videoWidth,h=video.videoHeight;
    $('#studioFormat').textContent=w&&h?`${w} × ${h}`:(it.duration?fmt0(it.duration):'—');
    info();syncTransport(true);
  }

  // Cache the heavy minimap raster (waveform and all phrases); only the
  // viewport rectangle and current position are painted on playback.
  let revision=0, miniCache=null, currentNode=null;
  const oldRender=renderPhrases;
  renderPhrases=function(...a){revision++;const r=oldRender(...a);info();return r;};
  const oldDirty=setDirty;
  setDirty=function(...a){revision++;return oldDirty(...a);};
  markCurrent=function(){
    const t=video.currentTime||0, i=(S.phrases||[]).findIndex(p=>t>=p.start&&t<p.end);
    const next=i>=0?ph.querySelector(`.phc[data-i="${i}"]`):null;
    if(currentNode===next&&(!next||next.classList.contains('cur')))return;
    if(currentNode)currentNode.classList.remove('cur');currentNode=next;
    if(next)next.classList.add('cur');
  };
  drawMini=function(){
    const c=$('#tlMini');if(!c||!S.cur||!c.offsetWidth)return;
    const w=c.offsetWidth,h=22,dpr=Math.min(2,window.devicePixelRatio||1),D=Math.max(1e-3,dur()||1);
    const cw=Math.round(w*dpr),ch=Math.round(h*dpr),env=S.cur.env||S.cur.mwave||[],mx=marks();
    const key=[cw,ch,D,revision,S.selPh,ACC(),AC2(),isLight(),mx.map(m=>m.t+':'+m.name).join('|')].join('/');
    if(!miniCache||miniCache.key!==key||miniCache.project!==S.cur||miniCache.env!==env||TL.drag){
      const base=miniCache?.base||document.createElement('canvas');base.width=cw;base.height=ch;
      const g=base.getContext('2d');g.scale(dpr,dpr);g.clearRect(0,0,w,h);
      if(env.length&&S.cur._envN){const [lo,hi]=S.cur._envN;g.fillStyle=AC2A(.3);for(let x=0;x<w;x++){const i=Math.min(env.length-1,Math.floor(x/w*D/.02));const v=clamp((env[i]-lo)/Math.max(1,hi-lo),0,1);g.fillRect(x,h-v*h*.55,1,v*h*.55);}}
      (S.phrases||[]).forEach((p,i)=>{g.fillStyle=p.words.some(q=>q.miss)?'#e0605a':i===S.selPh?ACC():ACCA(.55);g.fillRect(p.start/D*w,4,Math.max(1.5,(p.end-p.start)/D*w),8);});
      mx.forEach(m=>{g.fillStyle=markColor(m.name);g.fillRect(m.t/D*w-1,0,2,h);});
      miniCache={base,key,project:S.cur,env};
    }
    if(c.width!==cw)c.width=cw;if(c.height!==ch)c.height=ch;
    const g=c.getContext('2d');g.setTransform(1,0,0,1,0,0);g.clearRect(0,0,cw,ch);g.drawImage(miniCache.base,0,0);
    g.setTransform(dpr,0,0,dpr,0,0);
    const a=TL.off/tlPps()/D*w,b=(TL.off+tlW())/tlPps()/D*w;
    g.strokeStyle=isLight()?'#5c6476':'#a3aab9';g.lineWidth=1;g.strokeRect(clamp(a,.5,w-.5),.5,Math.max(0,Math.min(w-1,b)-Math.max(.5,a)),h-1);
    g.fillStyle='#ff6b7a';g.fillRect((video.currentTime||0)/D*w,0,2,h);
  };

  // One cancellable playback loop, max 30 refreshes/sec. Direct timeline
  // edits/dragging still redraw immediately. No polling while paused/hidden.
  let raf=0,lastDraw=0;
  function stopLoop(){if(raf)cancelAnimationFrame(raf);raf=0;}
  function playbackFrame(now) {
    raf=0;if(!active()||video.paused||video.ended)return;
    if(now-lastDraw>=33){lastDraw=now;markCurrent();drawTL();syncTransport();}
    raf=requestAnimationFrame(playbackFrame);
  }
  function startLoop(){if(!raf&&active()&&!video.paused){lastDraw=0;raf=requestAnimationFrame(playbackFrame);}}
  video.onplay=()=>{hideShot();syncTransport(true);startLoop();};
  video.ontimeupdate=()=>{if(!active())return;if(video.paused||!raf){markCurrent();drawTL();}syncTransport();};
  for(const event of ['pause','ended','emptied'])video.addEventListener(event,()=>{stopLoop();if(active()){markCurrent();drawTL();syncTransport(true);}});
  for(const event of ['seeked','loadedmetadata','volumechange'])video.addEventListener(event,()=>{if(active()){markCurrent();syncTransport(true);if(event==='loadedmetadata')projectInfo();drawTL();}});
  document.addEventListener('visibilitychange',()=>{if(document.hidden)stopLoop();else if(active()){syncTransport(true);startLoop();}});
  const oldShow=show;
  show=function(id,...a){
    const r=oldShow(id,...a);
    // Rendering progress is an overlay, not a new workspace.
    if(id==='sProgress')return r;
    const on=section.classList.contains('on');H.classList.toggle('studio-editing',on);
    if(on){sizes();requestAnimationFrame(()=>{TL.w=0;TL.bw=0;drawTL();projectInfo();startLoop();});}
    else {stopLoop();if(!video.paused)video.pause();}
    return r;
  };
  const oldOpen=openEditor;
  openEditor=function(...a){
    if($('#phFind')?.value){$('#phFind').value='';$('#phFind').dispatchEvent(new Event('input'));}
    const r=oldOpen(...a);miniCache=null;currentNode=null;projectInfo();return r;
  };
  let resizeFrame=0;
  window.addEventListener('resize',()=>{if(!active()||resizeFrame)return;resizeFrame=requestAnimationFrame(()=>{resizeFrame=0;sizes();TL.w=0;TL.bw=0;drawTL();});});
  // A data attribute rather than overwriting the user's preference.
  H.classList.toggle('studio-editing',section.classList.contains('on'));
  projectInfo();
})();
