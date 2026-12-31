"""Run the real Qt loopback and voice page with fake speech I/O and no device access."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtTest import QTest

# Install fakes before the page initializes. Use the normal browser socket, turn
# debounce, restart timers, Qt tab switches and output control.
STUB = b"""
let starts=0, spokenCount=0;
Object.defineProperty(window,"SpeechRecognition",{value:class {
  start(){
    const i=++starts;
    setTimeout(()=>this.onstart?.(),5);
    if(i<=3){
      setTimeout(()=>this.onerror?.({error:"network"}),120);
      return;
    }
    const text=i===4?"mute replies":i===6?"speak replies":"turn "+i;
    const words=[{transcript:text}];
    setTimeout(()=>this.onresult?.({results:[words],resultIndex:0}),60);
    setTimeout(()=>{words.isFinal=true;this.onresult?.({results:[words],resultIndex:0})},110);
    setTimeout(()=>{
      if(closed) return;
      if(i===5 && (spokenCount || !muted || !document.querySelector("#words").textContent.includes("Answer"))){
        socket.send("final output-error"); return;
      }
      if(i>=7 && (muted || spokenCount!==i-6)){socket.send("final output-error");return;}
      if(i===NUMBER+3) {socket.send("final soak-complete");return;}
      this.onerror?.({error:"no-speech"});
    },PERIOD)
  }
  abort(){}
}});
Object.defineProperty(window,"SpeechSynthesisUtterance",{value:class {constructor(text){this.text=text}}});
Object.defineProperty(window,"speechSynthesis",{value:{
  getVoices(){return [{lang:"en-US",name:"Fake",localService:true}]},
  speak(u){if(u.volume===0)return;spokenCount++;u.onstart();setTimeout(()=>u.onend(),10)},cancel(){}
}});
"""
def run(args):
    from tools.operator_regression import check_imports
    app = args.app.resolve(strict=True)
    sys.path.insert(0, str(app))
    import flake_searcher
    check_imports(app)
    from test_browser_voice import LiveVoiceTest
    test = LiveVoiceTest()
    try:
        test.setUp()
        p,r = test.p,test.r
        p.hands_free.click()
        b = r.browser_voice
        stub = STUB.replace(b"NUMBER",str(args.turns).encode()).replace(b"PERIOD",str(args.period).encode())
        b.html = b.html.replace(b'<script>', b'<script>'+stub,1)
        assert stub in b.html and test.open.called
        turns = []
        def answer(text):
            turns.append(text)
            if text.startswith("turn "):
                b.begin_reply()
                b.reply("done","Answer "+text)
        t = time.monotonic()
        deadline = t+45+args.turns*(1.5+args.period/1000)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile, patch.object(r,"ask",answer):
            proc = subprocess.Popen([args.browser, "--headless=new", "--user-data-dir="+profile,
                                     "--no-first-run","--no-default-browser-check","--disable-background-networking",
                                     "--disable-sync","--mute-audio","--disable-extensions",
                                     test.open.call_args.args[0].toString()],
                                    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            try:
                page = None
                switched = False
                while time.monotonic()<deadline and r.browser_voice is b:
                    QTest.qWait(25)
                    if b.live and page is None:
                        page=b.page
                    if page is not None:
                        assert b.page is page and not b.paused
                    if turns and not switched:
                        p.host.tab_widget.setCurrentWidget(p.host.manual_tab)
                        QTest.qWait(35)
                        p.host.tab_widget.setCurrentWidget(p)
                        switched=True
                    if turns and turns[-1] in ("soak-complete","output-error"):
                        break
                expected=["turn 5"]+["turn "+str(i) for i in range(7,args.turns+4)]+["soak-complete"]
                assert turns==expected and b.live and r.browser_voice is b, (len(turns), turns[-3:],p.hint.text())
                assert not p.host.manual_tab.motion_controller.ser.writes
                print(f"v{flake_searcher.__version__} - {check_imports(app)} verified application modules")
                print(f"PASS {args.turns} final turns, 3 network failures, {args.turns-1} quiet gaps,"
                      f" mute and resume, tab switch, one socket, {time.monotonic()-t:.1f}s",flush=True)
                p.hands_free.click()
                assert not r.realtime
            finally:
                proc.terminate()
                try:
                    proc.wait(5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
    finally:
        test.doCleanups()

if __name__=="__main__":
    browser = shutil.which("google-chrome") or next((p for p in (
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe") if Path(p).is_file()), None)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser",default=browser)
    parser.add_argument("--app",type=Path,default=ROOT,help="Application root to exercise")
    parser.add_argument("--turns",type=int,default=10)
    parser.add_argument("--period",type=int,default=1000,help="Listening interval per turn in milliseconds")
    args=parser.parse_args()
    if not args.browser or args.turns<4 or args.period<750:
        parser.error("Supply Chrome or Edge, at least 4 turns and at least 750 ms per turn.")
    if not __debug__:
        parser.error("Run without -O so assertions are active.")
    with tempfile.TemporaryDirectory() as home:
        os.environ.update(HOME=home, USERPROFILE=home)
        run(args)
