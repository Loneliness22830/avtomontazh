"""Real Chromium coverage for personal template manager, persistence, song-to-done."""
import json,os,socket,subprocess,sys,tempfile,time
from pathlib import Path
from playwright.sync_api import sync_playwright
from test_studio_ui import APP,fixture,wait_json


def main():
    with tempfile.TemporaryDirectory(prefix="avt-catalog-") as td:
        tmp=Path(td)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        env={**os.environ,"LOCALAPPDATA":str(tmp/"data"),"AVT_OUT_DIR":str(tmp/"out"),
             "AVT_NO_WINDOW":"1","AVT_NO_RESTART":"1","AVT_FAKE_ASR":"1","AVT_PORT":str(port),"AVT_UPDATE_DELAY":"3600"}
        clip=fixture(tmp,env);url=f"http://127.0.0.1:{port}"
        with (tmp/"app.log").open("w+") as log:
            proc=subprocess.Popen([sys.executable,"-u",str(APP/"app.py")],cwd=APP,env=env,stdout=log,stderr=subprocess.STDOUT)
            try:
                wait_json(url+"/api/ping")
                with sync_playwright() as pw:
                    opts={"headless":True,"args":["--no-sandbox"]}
                    if os.getenv("AVT_TEST_CHROMIUM"):opts["executable_path"]=os.environ["AVT_TEST_CHROMIUM"]
                    browser=pw.chromium.launch(**opts);page=browser.new_page(viewport={"width":1440,"height":900},reduced_motion="reduce")
                    errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
                    init="localStorage.setItem('avt_wizard','1');localStorage.setItem('avt_welcome','1');localStorage.setItem('avt_seen_ver','999999')"
                    page.add_init_script(init);page.goto(url,wait_until="load")
                    page.wait_for_function("S.cfg && SG.loaded && Object.keys(SG.templates).length>0 && document.querySelector('.tpl .tpm')")
                    page.locator('.navi[data-sec="secSongs"]').click()
                    page.evaluate("async()=>{const s=SG.lib.find(x=>x.title==='Studio sample');await openSong(s.id,true)}")
                    page.wait_for_function("!document.querySelector('#sgD').classList.contains('hidden')")
                    page.locator('#dSteps [data-st="look"]').click()
                    def menu(key):
                        flag=f'.tpl[data-k="{key}"]' if not key.startswith('m:') else f'.tpl.mine[data-name="{key[2:]}"]'
                        page.locator(flag).scroll_into_view_if_needed(timeout=8000);page.locator(flag).hover();page.locator(flag+" .tpm").click(timeout=8000)
                        return page.locator(".tpmenu")
                    menu("star").locator('[data-manage="edit"]').click()
                    page.locator(".tpldialog input").fill("My Fixture")
                    page.locator(".tpldialog [data-ok]").click()
                    page.wait_for_function("templateEditName==='My Fixture'")
                    page.evaluate("saveLook('size',1.35)")
                    page.wait_for_function("async()=> (await api('/api/presets',{list:true})).looks['My Fixture']?.size===1.35")
                    page.locator('#lkEditTemplate button').click()
                    page.locator('.tpl.mine[data-name="My Fixture"]').wait_for()
                    # Create category, move template to it, rename and duplicate.
                    menu("m:My Fixture").locator('[data-new]').click()
                    page.locator('.tpname').fill("Favorites Test");page.locator('.tpname').press("Enter")
                    page.wait_for_function("JSON.parse(LS.get('avt_tpltabs')).tabs.some(x=>x.name==='Favorites Test')")
                    cat=page.evaluate("JSON.parse(LS.get('avt_tpltabs')).tabs.find(x=>x.name==='Favorites Test').id")
                    page.locator(f'.tptabs [data-p="{cat}"]').click()
                    menu("m:My Fixture").locator('[data-manage="rename"]').click()
                    page.locator(".tpldialog input").fill("Renamed Test");page.locator(".tpldialog [data-ok]").click()
                    page.locator('.tpl.mine[data-name="Renamed Test"]').wait_for()
                    assert page.evaluate("JSON.parse(LS.get('avt_tpltabs')).at['m:Renamed Test']")==cat
                    menu("m:Renamed Test").locator('[data-manage="duplicate"]').click()
                    page.wait_for_function("document.querySelectorAll('.tpl.mine').length===2")
                    copy=page.evaluate("Array.from(document.querySelectorAll('.tpl.mine')).map(x=>x.dataset.name).find(x=>x!=='Renamed Test')")
                    menu("m:"+copy).locator('[data-p="-"]').click()
                    page.locator('.tptabs [data-p="-"]').click()
                    menu("m:"+copy).locator('[data-manage="delete"]').click();page.locator(".tpldialog [data-ok]").click()
                    page.wait_for_function("document.querySelectorAll('.tpl.mine').length===1")
                    page.locator(f'.tptabs [data-p="{cat}"]').click()
                    # Cross-origin/profile restoration: new browser context has
                    # empty localStorage, but disk-backed choices survive.
                    page.evaluate("S.volume=0;savePrefs();LS.set('avt_catalog_probe','latest');navTo('secSongs')")
                    page.wait_for_function("JSON.parse(LS.get('avt_prefs')).volume===0")
                    page.wait_for_timeout(700)
                    second=browser.new_context(viewport={"width":1440,"height":900}).new_page()
                    second.add_init_script(init);second.on("pageerror",lambda e:errors.append(str(e)))
                    second.goto(url,wait_until="load");second.wait_for_function("S.cfg && SG.loaded && document.querySelector('.tpl.mine[data-name=\"Renamed Test\"]')")
                    assert second.evaluate("S.volume") == 0
                    assert second.evaluate("LS.get('avt_catalog_probe')")=="latest"
                    assert second.evaluate("LS.get('avt_tpltabs_current')")==cat
                    # The exact source song (not a guessed title) is moved and
                    # the video remains in the unpublished folder.
                    # Review endpoint uses explicit status setter: use UI drag to
                    # transfer pending video, then click the actual song button.
                    second.locator('.navi[data-sec="secReady"]').click()
                    second.locator('[data-review=start]').click()
                    second.locator('#rGrid .rc:not(.hidden)').filter(has_text='Studio sample').first.drag_to(second.locator('[data-review=unpub]'))
                    second.wait_for_function("async p=>(await api('/api/outputs/review',{path:p})).review_state==='unpub'",arg=str(clip))
                    second.locator('[data-review=unpub]').click()
                    second.locator('#rGrid .rc:not(.hidden) [data-song-done]').click()
                    second.wait_for_function("async()=> (await api('/api/library')).done.some(x=>x.title==='Studio sample')")
                    assert clip.exists()
                    assert second.evaluate("async p=>(await api('/api/outputs/review',{path:p})).review_state",str(clip))=="unpub"
                    second.locator('.navi[data-sec="secQueue"]').click()
                    second.locator('#batchPrepare').click()
                    second.locator('#batchTemplates input[value="m:Renamed Test"]').wait_for(timeout=12000)
                    second.locator('#batchTemplates input[value="m:Renamed Test"]').check()
                    second.locator('#batchLength').fill('22');second.locator('#batchLength').press('Tab')
                    assert second.evaluate("JSON.parse(LS.get('avt_batch_prefs')).templates.includes('m:Renamed Test')")
                    assert second.evaluate("JSON.parse(LS.get('avt_batch_prefs')).fields.batchLength")=='22'
                    assert not errors,errors
                    browser.close()
                    print("Catalog UI passed: create/edit/rename/duplicate, hide/delete, categories, cross-profile persistence, source-song done.")
            finally:
                proc.terminate()
                try:proc.wait(timeout=5)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
                if sys.exc_info()[0]:log.seek(0);print(log.read()[-6000:])

if __name__=="__main__":main()
