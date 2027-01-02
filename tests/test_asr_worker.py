"""Simulated decoder output through the production worker, with no model downloads."""
import os,sys,tempfile
from pathlib import Path
from types import SimpleNamespace as Obj

ROOT=Path(__file__).resolve().parents[1]/'avtomontazh'
sys.path.insert(0,str(ROOT))

def main():
    with tempfile.TemporaryDirectory(prefix="avt-asr-") as td:
        root=Path(td);os.environ["LOCALAPPDATA"]=str(root)
        import worker as W
        E=W.E
        E.CACHE_DIR=root/"cache"
        W.FAKE=False
        calls=[];events=[]
        class Decoder:
            def transcribe(self,source,**kw):
                calls.append(kw)
                text="Дякую за перегляд!" if len(calls)==1 else "I found my own map and you know it"
                words=[Obj(word=t,start=i*.3,end=i*.3+.25,probability=.95) for i,t in enumerate(text.split())]
                return iter([Obj(words=words,end=3,text=text)]),Obj(language="uk" if len(calls)==1 else "en")
        W.ensure_whisper=lambda *a:Decoder()
        W.emit=lambda **ev:events.append(ev)
        W.separate=lambda cid,song,start,duration,out:Path(out).write_bytes(b"synthetic fixture")
        E.run=lambda argv:Path(argv[-1]).write_bytes(b"synthetic fixture")
        E.voice_envelope=lambda _: []
        src=root/"dummy.wav";src.write_bytes(b"synthetic fixture")
        req={"song":str(src),"start":0,"duration":8,"quality":"fast","language":"uk",
             "lyrics":"I found my own map and you know it","align":False}
        W.cmd_recognize("case1",req)
        result=[e for e in events if e["type"]=="result"][-1]
        assert len(calls)>=2 and all(x["language"]=="en" for x in calls),calls
        assert [w["text"] for w in result["words"]]==req["lyrics"].split()
        before=len(calls);W.cmd_recognize("cached",req);assert len(calls)==before
        W.cmd_recognize("new-hint",{**req,"lyrics":"You and I found our own map today"})
        assert len(calls)>before
        print("ASR worker passed: English forced from reference, hallucination removed, retry and cache checked.")

if __name__=="__main__":main()
