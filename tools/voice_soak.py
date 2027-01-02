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
# The other peer is in the same document. Neither endpoint opens a real device.
LOOPBACK = b"""
{
  socket.send(offer.sdp);
  const peer=window.testPeer=new RTCPeerConnection();
  async function relay(other, candidate){
    if(!candidate) return;
    while(!other.remoteDescription && !closed) await new Promise(r=>setTimeout(r,5));
    if(!closed) await other.addIceCandidate(candidate);
  }
  peer.onicecandidate=e=>relay(pc,e.candidate);
  pc.onicecandidate=e=>relay(peer,e.candidate);
  const context=window.toneContext=new AudioContext();
  await context.resume();
  const oscillator=context.createOscillator(), sink=context.createMediaStreamDestination();
  oscillator.connect(sink);
  oscillator.start();
  peer.addTrack(sink.stream.getAudioTracks()[0],sink.stream);
  await peer.setRemoteDescription(offer);
  const answer=await peer.createAnswer();
  await peer.setLocalDescription(answer);
  socket.send("testanswer "+answer.sdp);
}
"""


def native_loopback(args):
    from tools.compare_agent import wait_until
    from tools.live_voice_dialogue import test_page
    from test_browser_voice import LiveVoiceTest
    from flake_searcher.native_tools import NativeTools
    test = LiveVoiceTest()
    try:
        test.setUp()
        p, r = test.p, test.r
        r.tools = NativeTools(r)
        p.voice.waveform = "auto"
        p.hands_free.click()
        b = r.browser_voice
        assert b.direct and b.managed and test.open.called
        r.cwd = Path.cwd()
        output = (LOOPBACK.replace(b"pc", b"speaker")
                  .replace(b"socket.send(offer.sdp);", b'socket.send("speaker "+offer.sdp);')
                  .replace(b"testanswer ", b"testvoice ")
                  .replace(b"testPeer", b"replyPeer").replace(b"toneContext", b"replyContext"))
        output += b"""
        setInterval(async()=>{
          if(closed || !liveStarted || socket.readyState!==1) return;
          const outgoing=speaker.getSenders()[0]?.track;
          if(!outgoing || stream.getTracks().includes(outgoing)){
            socket.send("test-source invalid"); return;
          }
          const stats=await window.replyPeer.getStats();
          for(const stat of stats.values()){
            if(!closed && stat.type==="inbound-rtp" && stat.kind==="audio" && stat.packetsReceived>1)
              socket.send("test-source "+stat.totalAudioEnergy);
          }
        },250);
        """
        b.html = test_page(b.html).replace(b"socket.send(offer.sdp);", LOOPBACK)
        b.html = b.html.replace(b'socket.send("speaker "+offer.sdp);', output)
        assert LOOPBACK in b.html and output in b.html
        energy, local, outgoing = [], [], []
        receive = b.receive

        def monitor(peer, data):
            if peer is b.page and data.startswith("testanswer "):
                r.audio_event("started", dict(version="v3", realtimeSessionId="fixture"))
                r.audio_event("sdp", dict(sdp=data[11:]))
            elif peer is b.page and data.startswith("testvoice "):
                r.from_codex(dict(id="speaker-open", result=dict(thread=dict(id="speaker"), model=r.identity[1])))
                for kind in ("started", "sdp"):
                    r.from_codex(dict(method="thread/realtime/"+kind, params=dict(
                        threadId="speaker", realtimeSessionId="out", sdp=data[10:])))
            elif peer is b.page and data.startswith("test-source "):
                outgoing.append(data.split()[1])
            elif peer is b.page and data.startswith("trial-energy "):
                energy.append(float(data.split()[1]))
            elif peer is b.page and data == "trial-local":
                local.append(data)
            else:
                receive(peer, data)

        b.receive = monitor
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
            proc = subprocess.Popen([args.browser, "--headless=new", "--user-data-dir="+profile,
                                     "--no-first-run", "--no-default-browser-check", "--disable-extensions",
                                     "--disable-background-networking", "--use-mock-keychain", "--mute-audio",
                                     "--use-fake-device-for-media-stream", "--autoplay-policy=no-user-gesture-required",
                                     test.open.call_args.args[0].toString()],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                wait_until(lambda: b.live, 20)
                QTest.qWait(500)
                assert not energy
                r.speak_status("Test reply")
                wait_until(lambda: len(energy) > 1 and energy[-1] > energy[0], 20)
                for i in range(5):
                    b.deliver(f"Caption {i}", receipt=True)
                    QTest.qWait(250)
                    p.call_speak.setChecked(False)
                    QTest.qWait(400)
                    n = len(energy)
                    QTest.qWait(500)
                    assert len(energy) == n
                    p.call_speak.setChecked(True)
                    wait_until(lambda: len(energy) > n and energy[-1] > energy[n-1], 5)
                assert b.live and not local and not p.host.manual_tab.motion_controller.ser.writes
                assert outgoing and set(outgoing) == {"0"}, outgoing
                print("PASS native WebRTC loopback, verified digital silence on reply sender, "
                      "5 mute cycles, no speech synthesis", flush=True)
                p.hands_free.click()
                assert not r.realtime
            finally:
                proc.terminate()
                proc.wait(timeout=10)
    finally:
        test.doCleanups()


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
                                     "--disable-sync","--mute-audio","--disable-extensions","--use-mock-keychain",
                                     "--disable-background-timer-throttling","--disable-renderer-backgrounding",
                                     "--disable-backgrounding-occluded-windows",
                                     test.open.call_args.args[0].toString()],
                                    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            try:
                page = None
                switched = False
                while time.monotonic()<deadline and r.browser_voice is b:
                    if proc.poll() is not None:
                        raise RuntimeError(f"Isolated browser exited early ({proc.returncode})")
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
        native_loopback(args)
