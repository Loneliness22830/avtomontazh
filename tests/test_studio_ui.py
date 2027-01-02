"""Optional browser smoke tests for the actual local app.
Run with: python tests/test_studio_ui.py
Requires FFmpeg, Python Playwright and Chromium. AVT_TEST_CHROMIUM can point to
an installed Chromium executable. No ML downloads; no real user files.
"""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'avtomontazh'


def wait_json(url, timeout=20):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            with urllib.request.urlopen(url, timeout=1) as r:
                return json.load(r)
        except (OSError, TimeoutError):
            time.sleep(.2)
    raise AssertionError(f'Local app not responding: {url}')


def fixture(tmp, env):
    songs = tmp / 'songs'
    out = tmp / 'out'
    songs.mkdir()
    out.mkdir()
    audio = songs / 'Studio sample.wav'
    clip = out / 'Studio sample.mp4'
    subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-f','lavfi','-i','anullsrc=r=44100:cl=stereo','-t','8','-y',str(audio)], check=True)
    subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-f','lavfi','-i','color=c=0x24283b:size=360x640:rate=30',
                    '-i',str(audio),'-t','8','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac','-threads','2','-y',str(clip)], check=True)
    for name in ('Batch automatic.wav','Batch manual.wav'):
        subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-f','lavfi','-i','anullsrc=r=44100:cl=stereo','-t','15','-y',str(songs/name)], check=True)
    settings = tmp / 'data' / 'Avtomontazh'
    settings.mkdir(parents=True)
    (settings / 'settings.json').write_text(json.dumps({'eco':True,'songs_dir':str(songs),'lyrics_auto':False}), encoding='utf-8')
    # The backend payload is produced by the actual project reader.
    code = """
import sys, math
from pathlib import Path
import engine as E, production as P, library as L
p=E.new_project()
a,clip=sys.argv[1:3]
def phrase(t, texts):
    return {'start':t,'end':t+2.1,'words':[{'text':v,'s':t+i*.5,'e':t+(i+1)*.5} for i,v in enumerate(texts)]}
p.update(kind='lyric',song=a,song_name='Studio sample.wav',song_duration=8.0,output=clip,
         lyric=P.lyric_look(),style=P.default_style(),draft=True,seg_id='studio-test',
         phrases=[phrase(.2,['Тест','часу','і','слів']),phrase(2.31,['Другий','рядок','для','монтажу']),phrase(5.4,['Остання','фраза','проєкту'])],
         env=[int(15+12*abs(math.sin(i/9))) for i in range(800)])
P.save_project(p)
P.mark_new_output(clip)
L.save_song_data(L.song_id(Path(a)),lyrics="Тестовий текст")
"""
    subprocess.run([sys.executable,'-c',code,str(audio),str(clip)],cwd=APP,env=env,check=True)
    return clip


def main():
    with tempfile.TemporaryDirectory(prefix='studio-ui-') as td:
        tmp = Path(td)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        env = {**os.environ,'LOCALAPPDATA':str(tmp/'data'),'AVT_OUT_DIR':str(tmp/'out'),'AVT_NO_WINDOW':'1',
               'AVT_FAKE_ASR':'1','AVT_NO_RESTART':'1','AVT_PORT':str(port),'AVT_UPDATE_DELAY':'3600'}
        clip = fixture(tmp, env)
        url = f'http://127.0.0.1:{port}'
        log = tmp/'app.log'
        with log.open('w+', encoding='utf-8') as f:
            proc = subprocess.Popen([sys.executable,'-u',str(APP/'app.py')],cwd=APP,env=env,stdout=f,stderr=subprocess.STDOUT)
            try:
                wait_json(url+'/api/ping')
                with sync_playwright() as pw:
                    options = {'headless':True,'args':['--no-sandbox']}
                    if os.getenv('AVT_TEST_CHROMIUM'): options['executable_path'] = os.environ['AVT_TEST_CHROMIUM']
                    browser = pw.chromium.launch(**options)
                    page = browser.new_page(viewport={'width':1440,'height':900},reduced_motion='reduce')
                    errors = []
                    page.on('pageerror',lambda e: errors.append(str(e)))
                    page.add_init_script("localStorage.setItem('avt_wizard','1');localStorage.setItem('avt_welcome','1');localStorage.setItem('avt_seen_ver','999999')")
                    page.goto(url,wait_until='load')
                    page.wait_for_function("S.cfg && SG.loaded && document.querySelector('.studio-edhead')")
                    if page.get_by_text('Пропустити', exact=True).count() and page.get_by_text('Пропустити',exact=True).first.is_visible():
                        page.get_by_text('Пропустити',exact=True).first.click()
                    # Every main screen still navigates through its real button.
                    for sec in ('secSongs','secReady','secQueue','secSettings','secHelp','secHome'):
                        page.locator(f'.navi[data-sec="{sec}"]').click()
                        page.wait_for_function(f"document.querySelector('#{sec}').classList.contains('on')")
                    page.locator('.navi[data-sec="secSettings"]').click()
                    page.locator('.setl[data-pg="look"]').click()
                    assert page.locator('.sethd h2').inner_text() == 'Вигляд програми'
                    page.locator('#stTheme button[data-v="light"]').click()
                    page.wait_for_function("document.documentElement.dataset.theme==='light'")
                    page.locator('#stTheme button[data-v="dark"]').click()
                    page.wait_for_function("document.documentElement.dataset.theme==='dark'")
                    for close in page.locator(".ntfs .nx").all():
                        if close.is_visible(): close.click()
                    screenshot_dir = os.getenv('AVT_TEST_SCREENSHOTS')
                    if screenshot_dir:
                        Path(screenshot_dir).mkdir(parents=True,exist_ok=True)
                        page.screenshot(path=str(Path(screenshot_dir)/'settings.png'))
                        page.locator('.navi[data-sec="secHome"]').click()
                        page.screenshot(path=str(Path(screenshot_dir)/'home.png'))
                        page.locator('.navi[data-sec="secSongs"]').click()
                        page.screenshot(path=str(Path(screenshot_dir)/'songs.png'))
                    # Open a real saved project, using the same controller as the
                    # pencil action on an exported video.
                    page.evaluate('(path)=>editVideo(path)',str(clip))
                    page.wait_for_function("document.querySelector('#sResult').classList.contains('on') && S.cur && S.phrases.length===3")
                    page.wait_for_function("document.querySelector('#video').readyState>=1",timeout=12000)
                    page.wait_for_timeout(250)
                    assert page.locator('#studioProjectTitle').inner_text() == 'Studio sample'
                    assert page.locator('#studioInspector').is_visible()
                    assert page.locator('#tlCanvas').is_visible()
                    def assert_rail_badge():
                        # Reproduce a new-video badge while editing; this
                        # must not push the rail icon away from its centre.
                        page.evaluate("""() => { const b=document.querySelector('#navNew2'); b.textContent='+1'; b.classList.remove('hidden'); }""")
                        item=page.locator('.navi[data-sec="secReady"]')
                        icon=item.locator('.ni').bounding_box()
                        badge=item.locator('.nbadge').bounding_box()
                        button=item.bounding_box()
                        assert abs(icon['x']+icon['width']/2 - (button['x']+button['width']/2)) < 2, (icon,button)
                        assert badge['x'] >= button['x'] and badge['x']+badge['width'] <= button['x']+button['width']+1, (badge,button)
                        assert badge['y']+badge['height'] <= icon['y']+1, (badge,icon)
                    assert_rail_badge()
                    assert not page.locator('.studio-text-tools').evaluate('el=>el.open')
                    page.locator('.studio-text-tools summary').click()
                    assert page.locator('#btnTap').is_visible()
                    page.locator('.studio-text-tools summary').click()
                    def bounds(selector):
                        return page.locator(selector).bounding_box()
                    if screenshot_dir: page.screenshot(path=str(Path(screenshot_dir)/'editor.png'))
                    prev,ins,tl=bounds('.studio-stage'),bounds('#studioInspector'),bounds('#tlDock')
                    assert tl['width'] > prev['width'] and tl['y'] >= prev['y']+prev['height']-1, (prev,ins,tl)
                    assert ins['x'] >= prev['x']+prev['width']-1, (prev,ins)
                    assert page.locator('#studioSeek').get_attribute('max') == '8'
                    if screenshot_dir: page.screenshot(path=str(Path(screenshot_dir)/'editor.png'))
                    page.locator('#studioNext').click()
                    assert page.evaluate("document.querySelector('#video').currentTime") > .8
                    page.locator('#studioPlay').click()
                    page.wait_for_function("!document.querySelector('#video').paused")
                    page.wait_for_timeout(450)
                    page.locator('#studioPlay').click()
                    assert page.evaluate("document.querySelector('#video').paused")
                    page.locator('#studioMute').click()
                    assert page.evaluate("document.querySelector('#video').muted")
                    page.locator('#studioMute').click()
                    page.locator('#phFind').fill('Другий')
                    assert page.locator('#phList .phc:visible').count() == 1
                    page.locator('#phFind').fill('')
                    page.locator('#phList .phc[data-i="1"] .chip[data-k="0"]').click()
                    assert page.evaluate("S.selPh") == 1
                    page.locator('.wtext').fill('Змінений')
                    assert page.evaluate("S.phrases[1].words[0].text") == 'Змінений'
                    assert page.locator('#btnApply').is_enabled()
                    page.locator('#btnUndo').click()
                    assert page.evaluate("S.phrases[1].words[0].text") == 'Другий'
                    page.locator('#btnRedo').click()
                    assert page.evaluate("S.phrases[1].words[0].text") == 'Змінений'
                    # Word editor: the old flex row compressed the input to
                    # a sliver and pushed deletion offscreen. Exercise narrow,
                    # default and wide adjustable inspector widths.
                    page.locator('#phList .phc[data-i="1"] .chip[data-k="0"]').click()
                    assert page.locator('.wtext').input_value() == 'Змінений'
                    for width in (260,370,560):
                        page.evaluate("(w)=>document.querySelector('#sResult .res').style.setProperty('--studio-inspector',w+'px')",width)
                        page.wait_for_timeout(100)
                        dims=page.evaluate("""()=>{const el=document.querySelector('.wed'),r=el.getBoundingClientRect(),i=el.querySelector('.wtext').getBoundingClientRect();
                          return {outer:r.width,input:i.width,overflow:[...el.querySelectorAll('input,select,button')].map(c=>[c.className,c.getBoundingClientRect()]).filter(([_,b])=>b.width&&(b.left<r.left-1||b.right>r.right+1)).map(([c])=>c)}}""")
                        assert dims['input']>=dims['outer']-32 and dims['input']>=145,dims
                        assert not dims['overflow'],dims
                        assert page.locator('.wed [data-a="del"]').is_enabled()
                    page.evaluate("document.querySelector('#sResult .res').style.removeProperty('--studio-inspector')")
                    page.locator('.wtext').fill('Змінений текст')
                    assert page.locator('#studioSelText').inner_text().startswith('Змінений текст')
                    assert page.locator('#phList .phc.sel .chip.on').inner_text()=='Змінений текст'
                    page.locator('.wtext').press('Enter')
                    assert page.evaluate("S.phrases[1].words.length")==4
                    page.locator('.wtext').fill('Змінений')
                    page.locator('.wtext').press('Enter')
                    if screenshot_dir: page.locator('.wed').screenshot(path=str(Path(screenshot_dir)/'word-inspector.png'))
                    page.locator('.wed [data-a="next"]').click()
                    assert page.locator('.wtext').input_value()=='рядок'
                    page.locator('.wed [data-a="prev"]').click()
                    assert page.locator('.wtext').input_value()=='Змінений'
                    before_words=page.evaluate("JSON.stringify(S.phrases)")
                    expected_onsets=page.evaluate("S.phrases[1].words.slice(1).map(w=>wShow(S.phrases[1],w))")
                    before_neighbours=page.evaluate("JSON.stringify([S.phrases[0],S.phrases[2]])")
                    requested_snap=[]
                    page.on('request',lambda req:requested_snap.append(req.url) if req.url.endswith('/api/snap') else None)
                    page.locator('.wed [data-a="del"]').click()
                    assert page.locator('.wtext').input_value()=='рядок'
                    assert page.evaluate("S.phrases[1].words.map(w=>w.text)")==['рядок','для','монтажу']
                    assert page.evaluate("S.phrases[1].words.map(w=>wShow(S.phrases[1],w))")==expected_onsets
                    assert page.evaluate("JSON.stringify([S.phrases[0],S.phrases[2]])")==before_neighbours
                    page.wait_for_timeout(350)
                    assert not requested_snap,requested_snap
                    page.locator('#btnUndo').click()
                    assert page.evaluate("JSON.stringify(S.phrases)")==before_words
                    page.locator('#btnRedo').click()
                    assert page.evaluate("S.phrases[1].words.length")==3
                    page.locator('#btnUndo').click()
                    assert page.evaluate("JSON.stringify(S.phrases)")==before_words
                    # Deleting the final word removes the empty phrase;
                    # all three deletions are individually undoable.
                    page.locator('#phList .phc[data-i="2"] .chip[data-k="0"]').click()
                    for _ in range(3):page.locator('.wed [data-a="del"]').click()
                    assert page.evaluate("S.phrases.length")==2
                    for _ in range(3):page.locator('#btnUndo').click()
                    assert page.evaluate("JSON.stringify(S.phrases)")==before_words
                    page.evaluate("selectPhrase(1,-1)")
                    page.locator('#tlFit').click()
                    word_point=page.evaluate("()=>{const p=S.phrases[1],w=p.words[0];return {x:(wShow(p,w)+wHide(p,w))/2*tlPps()-TL.off,y:TL.pad+16+TL.rowP+8+TL.rowW/2}}")
                    page.locator('#tlCanvas').click(position=word_point)
                    assert page.evaluate("S.selPh===1 && S.selW===0")
                    assert page.locator('.wtext').input_value()=='Змінений'
                    assert page.evaluate("document.querySelector('#video').currentTime>=wShow(S.phrases[1],S.phrases[1].words[0]) && document.querySelector('#video').currentTime<wHide(S.phrases[1],S.phrases[1].words[0])")
                    # Inspector groups, per-phrase motion, bulk apply and undo.
                    page.locator('.tabs button[data-t="tLyric"]').click()
                    assert page.locator('#tLyric .studio-ins-group').count() >= 5
                    assert page.locator('#eOpts .opt').count() >= 20
                    if screenshot_dir: page.screenshot(path=str(Path(screenshot_dir)/'inspector-style.png'))
                    page.locator('#studioMotionJump').click()
                    assert page.locator('#tMotion').is_visible()
                    assert page.locator('#studioSelText').inner_text().startswith("Змінений")
                    before_motion=page.evaluate("JSON.stringify(S.phrases)")
                    page.locator('#studioMotion_enter').select_option('fade')
                    page.locator('#studioMotionMs_enter').fill('400')
                    page.locator('#studioMotionMs_enter').press('Tab')
                    page.locator('#studioMotion_exit').select_option('zoom')
                    assert page.evaluate("S.phrases[1].motion.enter_ms") == 400
                    assert page.evaluate("S.phrases[1].motion.exit") == 'zoom'
                    assert page.evaluate("!S.phrases[0].motion && !S.phrases[2].motion")
                    assert page.evaluate("cleanPhrases()[1].motion.exit") == 'zoom'
                    if screenshot_dir: page.screenshot(path=str(Path(screenshot_dir)/'inspector-motion.png'))
                    page.locator('#studioMotionBody .studio-motion-card').first.locator('[data-all]').click()
                    assert page.evaluate("S.phrases.every(p=>p.motion.enter==='fade'&&p.motion.enter_ms===400)")
                    assert page.evaluate("S.phrases[1].motion.exit==='zoom'&&!S.phrases[0].motion.exit")
                    page.locator('#btnUndo').click()
                    assert page.evaluate("!S.phrases[0].motion && S.phrases[1].motion.exit==='zoom'")
                    page.locator('#btnRedo').click()
                    assert page.evaluate("S.phrases.every(p=>p.motion.enter==='fade')")
                    rendered=page.evaluate("async()=> (await api('/api/scene',{pid:S.cur.pid,phrases:cleanPhrases(),style:S.style,lyric:S.lyricEdit})).ass")
                    assert r"\fade(" in rendered
                    # Context menu selects the correct timeline phrase and opens the inspector.
                    page.locator('#tlFit').click()
                    pos=page.evaluate("()=>({x:(S.phrases[2].start+S.phrases[2].end)/2*tlPps()-TL.off,y:TL.pad+16+12})")
                    page.locator('#tlCanvas').click(button='right',position=pos)
                    assert page.evaluate("S.selPh") == 2
                    assert page.locator('#tMotion').is_visible()
                    page.locator('#studioMotion_enter').select_option('auto')
                    page.locator('#studioMotionBody .studio-motion-card').first.locator('[data-all]').click()
                    page.evaluate("selectPhrase(1,-1)")
                    page.locator('#studioMotion_exit').select_option('auto')
                    assert page.evaluate("JSON.stringify(S.phrases)") == before_motion
                    page.locator('.tabs button[data-t="tText"]').click()
                    # Close/adjacent cue boundaries: the old first-match
                    # hit-test grabbed the previous phrase even when the user
                    # selected the next phrase and pointed at its beginning.
                    page.locator('#tlFit').click()
                    page.evaluate("selectPhrase(1,-1)")
                    hit=page.evaluate("() => tlHit({offsetX:S.phrases[1].start*tlPps()-TL.off,offsetY:TL.pad+16+5})")
                    assert (hit['i'],hit['edge'])==(1,'a'), hit
                    prev_snapshot=page.evaluate("JSON.stringify(S.phrases[0])")
                    end_before=page.evaluate("S.phrases[1].end")
                    start_before=page.evaluate("S.phrases[1].start")
                    def drag_boundary(index, edge, delta, alt=False):
                        page.evaluate("(i)=>selectPhrase(i,-1)",index)
                        page.locator('#tlFit').click()
                        pt=page.evaluate("([i,edge,delta])=>({x:S.phrases[i][edge]*tlPps()-TL.off+(edge==='start'?1.5:-1.5),y:TL.pad+16+(edge==='start'?5:TL.rowP-8),dx:delta*tlPps()})",[index,edge,delta])
                        box=bounds('#tlCanvas')
                        if alt: page.keyboard.down('Alt')
                        page.mouse.move(box['x']+pt['x'],box['y']+pt['y'])
                        page.mouse.down()
                        page.mouse.move(box['x']+pt['x']+pt['dx'],box['y']+pt['y'],steps=6)
                        page.mouse.up()
                        if alt:page.keyboard.up('Alt')
                    # Normal mode, near a different cue: move start only.
                    drag_boundary(1,'start',.16)
                    assert page.evaluate("S.phrases[1].start") > start_before+.08
                    assert page.evaluate("S.phrases[1].end") == end_before
                    assert page.evaluate("JSON.stringify(S.phrases[0])") == prev_snapshot
                    # Drag left past the preceding cue: clamp to its end,
                    # not move or resize its neighbour. Then drag away again
                    # from the exact shared boundary.
                    drag_boundary(1,'start',-.5,alt=True)
                    assert abs(page.evaluate("S.phrases[1].start-S.phrases[0].end"))<.011
                    assert page.evaluate("JSON.stringify(S.phrases[0])") == prev_snapshot
                    hit=page.evaluate("() => tlHit({offsetX:S.phrases[1].start*tlPps()-TL.off,offsetY:TL.pad+16+5})")
                    assert (hit['i'],hit['edge'])==(1,'a'),hit
                    drag_boundary(1,'start',.10,alt=True)
                    assert page.evaluate("S.phrases[1].start-S.phrases[0].end") > .07
                    assert page.evaluate("JSON.stringify(S.phrases[0])") == prev_snapshot
                    # End of the earlier phrase can also be grabbed separately.
                    next_snapshot=page.evaluate("JSON.stringify(S.phrases[1])")
                    old_end=page.evaluate("S.phrases[0].end")
                    drag_boundary(0,'end',-.08,alt=True)
                    assert page.evaluate("S.phrases[0].end") < old_end-.04
                    assert page.evaluate("JSON.stringify(S.phrases[1])") == next_snapshot
                    page.evaluate("selectPhrase(1,-1)")
                    # Drag a phrase on the real canvas. Disable voice snapping
                    # for this test so the intended delta can be asserted.
                    page.locator('#tlFit').click()
                    before_time=page.evaluate("S.phrases[1].start")
                    pos=page.evaluate("({x:(S.phrases[1].start+.65)*tlPps()-TL.off,y:TL.pad+16+TL.rowP/2,delta:tlPps()*.15})")
                    cv=bounds('#tlCanvas')
                    page.keyboard.down('Alt')
                    page.mouse.move(cv['x']+pos['x'],cv['y']+pos['y'])
                    page.mouse.down()
                    page.mouse.move(cv['x']+pos['x']+pos['delta'],cv['y']+pos['y'],steps=5)
                    page.mouse.up()
                    page.keyboard.up('Alt')
                    changed_time=page.evaluate("S.phrases[1].start")
                    assert changed_time>before_time+.08,(before_time,changed_time)
                    page.locator('#studioInspectorToggle').click()
                    assert page.locator('.res').evaluate("e=>e.classList.contains('studio-preview-only')")
                    page.locator('#studioInspectorToggle').click()
                    page.locator('.studio-vgrip').focus()
                    before=bounds('#studioInspector')['width']
                    page.keyboard.press('ArrowLeft')
                    page.wait_for_timeout(100)
                    assert bounds('#studioInspector')['width'] > before
                    page.locator('.studio-hgrip').focus()
                    before=bounds('#tlDock')['height']
                    page.keyboard.press('ArrowUp')
                    page.wait_for_timeout(100)
                    assert bounds('#tlDock')['height'] > before
                    page.locator('#tlIn').click()
                    assert page.evaluate("TL.pps") is not None
                    page.locator('.edmore').click()
                    assert page.locator('#btnFolder').is_visible()
                    page.locator('.edmore').click()
                    page.set_viewport_size({'width':1024,'height':660})
                    page.wait_for_timeout(300)
                    assert page.locator('#studioPlay').is_visible() and page.locator('#btnApply').is_visible()
                    assert page.locator('#tlCanvas').is_visible()
                    assert_rail_badge()
                    if screenshot_dir:page.screenshot(path=str(Path(screenshot_dir)/'editor-small.png'))
                    page.set_viewport_size({'width':1440,'height':900})
                    page.wait_for_timeout(500)
                    if screenshot_dir:
                        page.mouse.move(70,60); page.wait_for_timeout(350);
                        page.screenshot(path=str(Path(screenshot_dir)/'editor.png'))
                    # Save via existing render path, then verify file and words
                    # survived serialisation, not simply UI state.
                    page.locator('#studioMotionJump').click()
                    page.evaluate("selectPhrase(1,-1)")
                    page.locator('#studioMotion_enter').select_option('blur')
                    page.locator('#studioMotion_exit').select_option('fade')
                    # Delete a different selected word and verify the rendered
                    # project (not just local DOM state) retains the deletion.
                    page.locator('.tabs button[data-t="tText"]').click()
                    page.locator('#phList .phc[data-i="2"] .chip[data-k="2"]').click()
                    page.locator('.wed [data-a="del"]').click()
                    assert page.evaluate("S.phrases[2].words.map(w=>w.text)")==['Остання','фраза']
                    page.locator('#btnApply').click()
                    page.wait_for_function("!S.dirty && document.querySelector('#sResult').classList.contains('on')", timeout=90000)
                    saved=json.loads(clip.with_suffix('.avt.json').read_text(encoding='utf-8'))
                    assert saved['phrases'][1]['words'][0]['text']=='Змінений'
                    assert [w['text'] for w in saved['phrases'][2]['words']]==['Остання','фраза']
                    assert abs(saved['phrases'][1]['start']-changed_time)<.03
                    assert saved['phrases'][1]['motion']=={'enter':'blur','enter_ms':300,'exit':'fade','exit_ms':300}
                    assert not saved['phrases'][0].get('motion') and not saved['phrases'][2].get('motion')
                    assert clip.stat().st_size > 1000
                    description = clip.with_name(clip.stem + ' — опис.txt').read_text(encoding='utf-8')
                    assert 'MusicL.F.' in description.split('— Варіанти підпису —')[-1]
                    assert '00y.01h' in description.split('— Варіанти підпису —')[-1]
                    page.evaluate('(path)=>editVideo(path)',str(clip))
                    page.wait_for_function("S.cur && S.phrases[1].words[0].text==='Змінений'")
                    page.wait_for_function("S.phrases[1].motion.enter==='blur' && S.phrases[1].motion.exit==='fade'")
                    # Batch configuration and queue remain separate, with per-song ranges.
                    page.evaluate("api('/api/queue/pause',{on:true})")
                    page.locator('.navi[data-sec="secQueue"]').click()
                    page.locator('#batchPrepare').click()
                    page.wait_for_function("document.querySelectorAll('#batchSongs .batch-song').length>=2 && document.querySelectorAll('#batchTemplates input').length>0")
                    assert page.locator('.batch-songmain').filter(has_text='Studio sample').count()==0
                    assert page.evaluate("async()=> (await api('/api/library')).songs.some(s=>s.title==='Studio sample')")
                    assert page.evaluate("async()=> (await api('/api/batch/library')).completed_hidden") >= 1
                    page.locator('#batchSearch').fill('Batch ')
                    page.locator('#batchSelectAll').click()
                    page.locator('#batchLength').fill('10')
                    page.locator('.batch-songmain').filter(has_text='Batch manual').click()
                    page.locator('#batchManual').click()
                    page.locator('#batchFrom').fill('2')
                    page.locator('#batchFrom').press('Tab')
                    page.locator('#batchTo').fill('12')
                    page.locator('#batchTo').press('Tab')
                    page.locator('#batchSubmit').click()
                    page.wait_for_function("document.querySelector('#batchQueue').classList.contains('accent')")
                    items=page.evaluate("async()=> (await api('/api/queue')).items")
                    assert len(items)==2,items
                    assert any(x.get('batch_auto') for x in items),items
                    assert any(x.get('range')==[2,12] and not x.get('batch_auto') for x in items),items
                    # Review prompts only after actual playback and safely transfers status.
                    page.locator('.navi[data-sec="secReady"]').click()
                    page.locator('[data-review=start]').click()
                    page.evaluate("async path=>{const r=await api('/api/outputs');const o=(r.outputs||r.items||r).find(x=>x.path===path);playVideo(o.video,o.title,o.path)}",str(clip))
                    page.wait_for_function("!!document.querySelector('.pv3 video') && document.querySelector('.pv3 video').readyState>=2")
                    page.evaluate("()=>{const v=document.querySelector('.pv3 video');v.currentTime=v.duration-.15;v.play()}")
                    page.locator('.review-prompt [data-no]').click(timeout=15000)
                    assert page.evaluate("async path=>(await api('/api/outputs/review',{path})).review_state",str(clip))=='start'
                    page.evaluate("async path=>{document.querySelector('.pv3')._closeDirect();const r=await api('/api/outputs');const o=(r.outputs||r.items||r).find(x=>x.path===path);playVideo(o.video,o.title,o.path)}",str(clip))
                    page.wait_for_function("document.querySelector('.pv3 video').readyState>=2")
                    page.evaluate("()=>{const v=document.querySelector('.pv3 video');v.currentTime=v.duration-.15;v.play()}")
                    page.locator('.review-prompt [data-yes]').click(timeout=15000)
                    assert page.evaluate("async path=>(await api('/api/outputs/review',{path})).review_state",str(clip))=='unpub'
                    page.evaluate("document.querySelector('.pv3')._closeDirect()")
                    # Real drag-and-drop, both card and table view. No file moves.
                    page.locator('[data-review=unpub]').click()
                    card = page.locator('#rGrid .rc:not(.hidden)').filter(has_text='Studio sample').first
                    card.drag_to(page.locator('[data-review=pub]'))
                    page.wait_for_function("async p=>(await api('/api/outputs/review',{path:p})).review_state==='pub'",arg=str(clip))
                    page.locator('[data-review=pub]').click()
                    page.locator('#xViews [data-v=list]').click()
                    row = page.locator('#xTable .xtr[data-path]').filter(has_text='Studio sample').first
                    row.drag_to(page.locator('[data-review=start]'))
                    page.wait_for_function("async p=>(await api('/api/outputs/review',{path:p})).review_state==='start'",arg=str(clip))
                    page.locator('[data-review=start]').click()
                    row.drag_to(page.locator('[data-review=unpub]'))
                    page.wait_for_function("async p=>(await api('/api/outputs/review',{path:p})).review_state==='unpub'",arg=str(clip))
                    assert clip.exists()
                    page.locator('#xViews [data-v=big]').click()
                    # Tray bridge uses actual server navigation and queue state.
                    page.evaluate("api('/api/tray/action',{action:'settings'})")
                    page.wait_for_function("document.querySelector('#secSettings').classList.contains('on')", timeout=8000)
                    assert page.evaluate("async()=> (await api('/api/queue')).paused")
                    page.evaluate("api('/api/tray/action',{action:'batch'})")
                    page.wait_for_function("document.querySelector('#secQueue').classList.contains('on')", timeout=8000)
                    assert not errors, errors
                    browser.close()
                    print('Studio UI: navigation, themes, real project, transport, search, edits, undo/redo, resize, cue drag, timeline, save/export, batch, review workflow, drag-and-drop, tray navigation passed.')
            finally:
                proc.terminate()
                try:proc.wait(timeout=5)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
                if sys.exc_info()[0]:
                    f.seek(0);print(f.read()[-6000:])


if __name__ == '__main__':
    main()
