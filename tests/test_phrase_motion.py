"""Phrase transitions: serialization, clipping, defaults and real libass pixels.
No source music: synthetic text and empty color background only.
"""
import copy, json, os, re, subprocess, sys, tempfile, unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "avtomontazh"
sys.path.insert(0, str(APP))
os.environ.setdefault("LOCALAPPDATA", tempfile.mkdtemp(prefix="avt-motion-data-"))
os.environ.setdefault("AVT_NO_WINDOW", "1")
import engine as E
import lyric as LY
import production as P

def ph(s,e,words=("Перевірка","тексту")):
    step=(e-s)/len(words)
    return {"start":s,"end":e,"words":[{"text":w,"s":s+i*step,"e":s+(i+1)*step} for i,w in enumerate(words)]}

class PhraseMotion(unittest.TestCase):
    def test_schema_and_resplit(self):
        source=ph(.2,2.2)
        source["motion"]={"enter":"fade","enter_ms":250,"exit":"blur","exit_ms":350}
        assert P.apply_edits([source])[0]["motion"]==source["motion"]
        assert E.resplit([source],1)[0]["motion"]==source["motion"]
        assert E.phrase_motion({"motion":{"enter":"oops","exit":"zoom","exit_ms":float("nan")}})=={"exit":"zoom","exit_ms":300}
        assert E.phrase_motion({"motion":{"enter":"none","enter_ms":5,"exit":"auto"}})=={"enter":"none"}
        assert E.motion_duration({"enter":"fade","enter_ms":1500},"enter",0,.3)==100
        assert E.phrase_motion({"motion":{"enter":"fade","enter_ms":-60,"exit":"zoom","exit_ms":10**10}})=={"enter":"fade","enter_ms":50,"exit":"zoom","exit_ms":1500}

    def test_global_envelope_split(self):
        p={"enter":"fade","enter_ms":600,"exit":"fade","exit_ms":600}
        # First/second word events fall inside the same global entrance.
        first=E.motion_body(r"{\pos(20,20)}A",0,.2,0,3,p)
        second=E.motion_body(r"{\pos(20,20)}B",.2,.4,0,3,p)
        self.assertIn(r"\fade(255,170,170,0,200,200,200)", first)
        self.assertIn(r"\fade(170,85,85,0,200,200,200)", second)
        # Untouched middle event is byte-for-byte unchanged.
        b=r"{\pos(20,20)\fad(50,100)}C"
        self.assertEqual(E.motion_body(b,1,2,0,3,p),b)
        out=E.motion_body(b,2.7,3,0,3,p)
        self.assertIn(r"\fade(128,128,255,0,0,0,300)",out)
        # Choosing only exit keeps existing default entrance.
        e=E.motion_body(b,0,3,0,3,{"exit":"fade","exit_ms":300})
        self.assertIn(r"\fade(255,0,255,0,50,2700,3000)",e)
        self.assertEqual(E.motion_body(b,0,3,0,3,{"enter":"none","exit":"none"}),r"{\pos(20,20)}C")

    def test_templates_render_motion(self):
        with tempfile.TemporaryDirectory() as wd:
            a=ph(.2,2.2,("Alpha","Beta"))
            b=ph(2.5,4.5,("Gamma","Delta"))
            a["motion"]={"enter":"zoom","enter_ms":450,"exit":"blur","exit_ms":400}
            for tpl in LY.TEMPLATES:
                with self.subTest(template=tpl):
                    st={**LY.LYRIC_DEFAULTS,"template":tpl,"intro":False,"sticker":False,"flicker":False}
                    base=copy.deepcopy(a);base.pop("motion")
                    default=LY.write_lyric_ass([base,b],5,360,640,st,Path(wd)/"default.ass",native=True)
                    edited=LY.write_lyric_ass([a,b],5,360,640,st,Path(wd)/"edited.ass",native=True)
                    # At least one explicit fade effect on text; base contains
                    # no \fade(...) and legacy \fad(...) are distinct.
                    added=[x for x in edited["events"] if r"\fade(" in x]
                    self.assertTrue(added, tpl)
                    self.assertTrue(any(r"\fsc" in x for x in added),tpl)
                    self.assertTrue(any(r"\blur" in x for x in added),tpl)
                    for x in added:
                        _,end=LY._event_span(x)
                        self.assertLessEqual(end,2.21)
                    self.assertFalse(any(r"\fade(" in x for x in default["events"]))
                    self.assertEqual(a["motion"]["enter"],"zoom")
            # No motion means an identical legacy event list.
            first=ph(0,2)
            normal=E.phrase_events(first,E.DEFAULT_STYLE,360,640)
            self.assertEqual(normal,E.phrase_events({**first,"motion":{"enter":"auto","exit":"auto"}},E.DEFAULT_STYLE,360,640))

    def test_real_pixels(self):
        if not E.FFMPEG:
            self.skipTest("ffmpeg unavailable")
        # Test the actual render using a plain opaque white lyric on black.
        # Use the ordinary render path, where no decorative background affects counts.
        p=ph(0,3,("TEST",))
        st={**E.DEFAULT_STYLE,"font":"DejaVu Sans","animation":"none","glow":0,"wm_on":False,"uppercase":False}
        with tempfile.TemporaryDirectory() as wd:
            for kind in ("fade","blur","zoom","none"):
                p["motion"]={"enter":kind,"enter_ms":600,"exit":kind,"exit_ms":600}
                E.write_ass([p],st,360,640,Path(wd)/"motion.ass",3)
                raw=subprocess.run([E.FFMPEG,"-loglevel","error","-f","lavfi","-i","color=black:s=360x640:r=10:d=3","-vf","ass=motion.ass","-pix_fmt","gray","-threads","1","-f","rawvideo","-"],cwd=wd,capture_output=True,check=True).stdout
                n=360*640
                vals=[sum(raw[i*n:(i+1)*n]) for i in (0,3,10,27,29)]
                if kind=="none":
                    self.assertEqual(vals[0],vals[2],kind)
                    self.assertEqual(vals[4],vals[2],kind)
                else:
                    self.assertLess(vals[0],vals[2]/5,(kind,vals))
                    self.assertLess(vals[4],vals[2]/2,(kind,vals))
                    self.assertGreater(vals[3],vals[4],(kind,vals))

if __name__=="__main__":
    unittest.main()
