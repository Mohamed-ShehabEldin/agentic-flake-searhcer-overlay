"""Exercise the browser boundary on loopback without login, microphone or speakers."""
from contextlib import ExitStack
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch, Mock

from PyQt5.QtCore import QUrl
from PyQt5.QtTest import QTest
from PyQt5.QtWebSockets import QWebSocket

import flake_searcher
from flake_searcher.provider_controls import CHATGPT
from tools.compare_agent import fixture


class LiveVoiceTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.p = fixture(stack, Path(stack.enter_context(tempfile.TemporaryDirectory()))).p
        p = self.p
        p.voice.waveform = "browser"  # This fixture explicitly exercises Browser speech.
        p.provider.setCurrentIndex(CHATGPT)
        p.transport.signed_in = True
        p.catalog_ready([dict(id="test-model", checked=True, effort=[], tools=True, vision=True)])
        self.r = p.native
        self.r.thread = "fixture"
        self.r.active = True
        self.r.claude = False
        self.r.identity = self.r.current()
        self.r.proc = Mock()
        self.rpc = stack.enter_context(patch.object(self.r, "rpc"))
        self.open = stack.enter_context(patch("flake_searcher.browser_voice.QDesktopServices.openUrl", return_value=True))
        self.mic = stack.enter_context(patch.object(self.r.audio, "start"))
        self.listen = stack.enter_context(patch.object(p.voice, "listen"))
        self.speak = stack.enter_context(patch.object(p.voice, "speak"))
        self.addCleanup(self.r.reset)

    def wait(self, condition):
        for _ in range(100):
            QTest.qWait(10)
            if condition():
                return
        self.fail("Voice signal timed out")

    def test_browser_reads_stream_then_final_only_suffix_once(self):
        from PyQt5.QtQml import QJSEngine
        page = (Path(flake_searcher.__file__).parent / "ui/voice.html").read_text(encoding="utf-8")
        reply = page[page.index("function reply(m)"):page.index("browser.onclick=")]
        engine = QJSEngine()
        result = engine.evaluate("""
            let buffer="", lastTurn=0, ignoreReply=false, words={}, spoken=[];
            function speak(text){ if(text.trim()) spoken.push(text.trim()); }
        """ + reply + """
            reply({turn:1, delta:"Yes. The speed is 0."});
            reply({turn:1, delta:"4 rev/s. "});
            const early=spoken.join("|");
            reply({turn:1, done:"Yes. The speed is 0.4 rev/s. All done."});
            reply({turn:2, delta:"This reply ends here."});
            reply({turn:2, done:"This reply ends here."});
            reply({turn:3, done:"Final only."});
            early+" / "+spoken.join("|");
        """)
        self.assertFalse(result.isError(), result.toString())
        self.assertEqual(result.toString(), "Yes. The speed is 0.4 rev/s. / "
                         "Yes. The speed is 0.4 rev/s.|All done.|This reply ends here.|Final only.")

    def test_browser_synthesis_from_stream_with_interruptions_and_device_failures(self):
        from PyQt5.QtQml import QJSEngine
        page = (Path(flake_searcher.__file__).parent / "ui/voice.html").read_text(encoding="utf-8")
        script = page[page.index('let preferred='):page.index("let restarting,")]
        shim = """
        let closed=false, unlock={hidden:true}, pc, language={value:"nl-NL",replaceChildren(){},add(){}},
            document={querySelector(){return {}}}, navigator={language:"nl-NL"},
            voices={replaceChildren(){},add(){}}, words={}, sent=[], played=[], timer,
            socket={readyState:1,send(x){sent.push(x)}},
            local={lang:"nl-NL",name:"Local",localService:true},
            available=[{lang:"nl-NL",name:"Cloud",localService:false},local],
            speechSynthesis={getVoices(){return available},speak(u){played.push(u)},cancel(){}};
        function Option(){}
        function SpeechSynthesisUtterance(text){this.text=text}
        function setTimeout(f){timer=f;return 1}
        function clearTimeout(){timer=null}
        function check(v){if(!v)throw Error("Unexpected playback state "+sent.join("|"))}
        """
        engine = QJSEngine()
        result = engine.evaluate(shim + script + """
        testVoice.onclick();
        check(!speech && played.length===1 && played[0].voice===local);
        played[0].onstart(); played[0].onend();
        check(sent.join("|")==="audio-playing|audio-ready");
        speech={};
        reply({turn:1,delta:"First sentence. Next sentence. "});
        check(played.length===3 && played[1].text==="First sentence.");
        reply({turn:1,done:"First sentence. Next sentence. More."});
        check(played.length===4 && played[3].text==="More.");
        played[1].onstart(); cancelSpeech();
        played[2].onerror({error:"not-allowed"});
        check(!speaking && sent.indexOf("audio-blocked")<0);
        available=[];
        reply({turn:2,done:"Later."});
        check(played.length===4);
        available=[local];refreshVoices();
        check(played.length===5 && played[4].text==="Later.");
        played[4].onerror({error:"not-allowed"});
        check(sent.pop()==="audio-blocked" && !unlock.hidden);
        unlock.onclick();
        check(unlock.hidden && played[5].text==="Later.");
        played[5].onstart();played[5].onend();
        muted=true;reply({turn:3,done:"Caption only."});
        check(played.length===6 && words.textContent==="Caption only.");
        muted=false;
        available=[];reply({turn:4,done:"Missing."});timer();
        check(sent.pop()==="audio-missing" && !speaking);
        available=[local];reply({turn:5,done:"Recovered."});
        played[6].onstart();played[6].onend();
        check(sent.pop()==="audio-ready" && !speaking);
        """)
        self.assertFalse(result.isError(), result.toString())

    def test_playback_status_is_separate_from_the_desktop_reader(self):
        p = self.p
        p.hands_free.click()
        bridge = self.r.browser_voice
        bridge.page = page = Mock()
        bridge.receive(page, "browser")
        self.assertTrue(p.speak.isHidden())
        self.assertFalse(p.playback.isHidden())
        bridge.receive(page, "audio-missing")
        self.assertEqual(p.playback.text(), "Check audio")
        self.assertIn("No local reply voice", p.log.toPlainText())
        bridge.receive(page, "audio-playing")
        self.assertEqual(p.playback.text(), "Speaking…")
        bridge.receive(page, "end")
        self.assertFalse(p.speak.isHidden())
        self.assertTrue(p.speak.isEnabled())
        self.assertTrue(p.playback.isHidden())
        self.speak.assert_not_called()
        self.rpc.assert_not_called()

    def test_call_output_toggle_leaves_input_and_provider_intact(self):
        import json
        p = self.p
        p.hands_free.click()
        bridge = self.r.browser_voice
        bridge.page = page = Mock()
        bridge.receive(page, "browser")
        self.assertTrue(p.call_speak.isVisible())
        self.assertTrue(p.call_speak.isChecked())
        with patch.object(self.r,"ask") as ask:
            bridge.receive(page,"final mute replies")
            self.assertFalse(p.call_speak.isChecked())
            self.assertTrue(json.loads(page.sendTextMessage.call_args.args[0])["muted"])
            self.assertTrue(p.call_active())
            self.assertIs(self.r.browser_voice,bridge)
            p.call_speak.click()
            self.assertFalse(json.loads(page.sendTextMessage.call_args.args[0])["muted"])
            bridge.receive(page,"final text replies only")
            bridge.receive(page,"final speak replies")
            self.assertTrue(p.call_speak.isChecked())
            ask.assert_not_called()
            bridge.receive(page,"final still here")
            ask.assert_called_once_with("still here")
        bridge.receive(page, "end")
        self.assertTrue(p.call_speak.isHidden())
        self.speak.assert_not_called()

    def test_listening_recovers_only_within_the_active_call(self):
        from PyQt5.QtQml import QJSEngine
        page = (Path(flake_searcher.__file__).parent / "ui/voice.html").read_text(encoding="utf-8")
        logic = page[page.index("let restarting,"):page.index("function caption(")]
        shim = """
        let closed=false, unlock={hidden:true}, speech, pc, speaker, quiet, stream, utterance="", speaking=false, ignoreReply=false,
            submitTimer, sent=[], timers=[], listeners=[], language={value:"fr-FR"}, navigator={},
            statusLine={}, start={}, end={}, alt={}, info={}, browser={}, route={}, audio={}, words={},
            stopStage={}, window={addEventListener(){}},
            socket={readyState:1,send(msg){sent.push(msg)},close(){this.readyState=3}};
        function setTimeout(call,ms){timers.push({call,ms});return timers.length}
        function clearTimeout(id){if(id)timers[id-1]=null}
        function fire(){const a=timers.filter(Boolean).sort((a,b)=>a.ms-b.ms)[0];
                        timers[timers.indexOf(a)]=null;a.call()}
        function stopTest(){}
        function cancelSpeech(){ignoreReply=true}
        function Recognition(){
            listeners.push(this);
            this.start=()=>this.onstart();
            this.abort=()=>{};
        }
        function finalText(text){let a=[{transcript:text}]; a.isFinal=true;
                                 speech.onresult({resultIndex:0,results:[a]});}
        function check(value){if(!value)throw Error("Unexpected state "+sent.join("|"))}
        """
        for case in [
            """
            finalText("stale phrase");speech.onend();fire();
            check(speech.lang==="fr-FR" && listeners.length===2);
            finalText("salut");fire();
            check(sent.indexOf("final stale phrase")<0 && sent.filter(x=>x==="final salut").length===1);
            speech.onerror({error:"network"});fire();
            check(sent.filter(x=>x==="browser").length===1);
            check(sent.filter(x=>x==="listening-resumed").length===2);
            speech.onend();end.onclick();
            check(!timers.some(Boolean) && socket.readyState===3);
            """,
            """speech.onerror({error:"not-allowed"});
               check(!closed && !speech && !timers.some(Boolean) && sent.pop()==="paused-not-allowed");
               end.onclick();check(closed);""",
            """for(let i=0;i<1440;i++){speech.onerror({error:"no-speech"});fire()}
               check(!closed && listeners.length===1441);
               finalText("still here");fire();check(sent.pop()==="final still here");
               end.onclick();check(closed&&!timers.some(Boolean));""",
            """for(let i=0;i<20;i++){
                 speech.onerror({error:"network"});
                 let next=timers.filter(Boolean).sort((a,b)=>a.ms-b.ms)[0];
                 check(next.ms===Math.min(30000,750*2**i));fire()
               }
               finalText("i am back");fire();check(sent.pop()==="final i am back");
               speech.onerror({error:"network"});end.onclick();check(closed&&!timers.some(Boolean));""",
            """announced=false;automatic=true;speech.onerror({error:"not-allowed"});
               check(!closed && !speech && !browser.hidden && !timers.some(Boolean));
               browser.onclick();check(announced && listeners.length===2);""",
            """for(let i=0;i<3;i++){speech.onend();fire()}speech.onend();
               check(!closed && !speech && listeners.length===4 && !timers.some(Boolean));
               check(sent.pop()==="paused-interruptions");
               browser.onclick();check(sent.pop()==="listening-resumed");
               end.onclick();check(closed);"""
        ]:
            engine = QJSEngine()
            result = engine.evaluate(shim + logic + "browser.onclick();" + case)
            self.assertFalse(result.isError(), result.toString())

    def test_no_downgrade_to_text_or_microphone(self):
        self.p.voice.local_only = True
        self.p.hands_free.click()
        self.assertFalse(self.p.hands_free.isChecked())
        self.open.assert_not_called()
        self.p.voice.local_only = False
        self.open.return_value = False
        self.p.hands_free.click()
        self.open.assert_called_once()
        self.assertFalse(self.r.realtime)
        self.assertFalse(self.p.hands_free.isChecked())
        self.listen.assert_not_called()
        self.speak.assert_not_called()
        self.mic.assert_not_called()

    def test_auto_audio_and_expert_control_are_independent(self):
        from flake_searcher.provider_controls import OFFLINE, CLAUDE, DEEPSEEK, OLLAMA, OPENAI
        p = self.p
        p.voice.waveform = "auto"
        self.assertTrue(p.policy.bar.isHidden())
        p.set_expert(True)
        self.assertFalse(p.policy.bar.isHidden())
        self.assertEqual(p.policy.strategy.count(), 4)
        self.assertEqual(p.policy.mode, "B")
        with patch.object(p,"account_action"):
            for provider, audio in ((CHATGPT,"live"), (OLLAMA,"standard"), (OFFLINE,"standard"),
                                    (CLAUDE,"browser"), (DEEPSEEK,"browser"), (OPENAI,"browser")):
                p.provider.setCurrentIndex(provider)
                for idx in range(4):
                    p.policy.strategy.setCurrentIndex(idx)
                    self.assertEqual(p.voice.waveform_mode(p),audio)
        self.open.assert_not_called()
        self.listen.assert_not_called()

    def test_blocked_sound_before_first_utterance(self):
        from PyQt5.QtQml import QJSEngine
        page = (Path(flake_searcher.__file__).parent / "ui/voice.html").read_text(encoding="utf-8")
        script = page[page.index("function checkSound()"):page.index("async function receive(e)")]
        engine = QJSEngine()
        result = engine.evaluate("""
            let muted=false, closed=false, speaking=false, generation=0, unlock={hidden:true},
                window={speechSynthesis:{},SpeechSynthesisUtterance:{}}, played=[], status="";
            function localVoices(){return [{localService:true}]}
            function playback(code){status=code}
            function SpeechSynthesisUtterance(text){this.text=text}
            const speechSynthesis={speak(u){played.push(u); if(played.length===1) u.onerror({error:"not-allowed"})}};
        """ + script + """
            checkSound();
            if(unlock.hidden || status!=="blocked" || played[0].volume!==0) throw Error("missing preflight");
            unlock.onclick();
            muted=true;
            checkSound();
            unlock.hidden && played.length===2 && status==="ready"
        """)
        self.assertFalse(result.isError(),result.toString())
        self.assertTrue(result.toBool())

    def test_consent_and_two_way_transport(self):
        p, r = self.p, self.r
        p.voice.waveform = "live"
        p.entry.setText("unsent draft")
        p.hands_free.click()
        b = r.browser_voice
        self.assertTrue(r.realtime)
        self.assertTrue(r.busy)
        self.assertEqual(self.open.call_args.args[0].fragment(), b.token)
        self.assertNotIn(b.token.encode(), b.html)
        self.assertIn(b"Start ChatGPT live audio", b.html)
        self.assertNotIn(b"__BRIDGE__", b.html)
        self.rpc.assert_not_called()
        url = QUrl(f"ws://127.0.0.1:{b.ws.serverPort()}")
        bad = QWebSocket(b.origin)
        bad.connected.connect(lambda: bad.sendTextMessage("wrong"))
        bad.open(url)
        QTest.qWait(60)
        self.assertIsNone(b.page)
        sock = QWebSocket(b.origin)
        messages = []
        sock.textMessageReceived.connect(messages.append)
        sock.connected.connect(lambda: sock.sendTextMessage(b.token))
        sock.open(url)
        self.wait(lambda: messages)
        self.assertEqual(messages, ["ready"])
        self.rpc.assert_not_called()
        offer = "v=0\r\nsynthetic"
        sock.sendTextMessage(offer)
        self.wait(lambda: self.rpc.called)
        self.assertEqual(self.rpc.call_args.args, (6, "thread/realtime/start"))
        params = self.rpc.call_args.kwargs
        self.assertEqual(params["transport"], dict(type="webrtc", sdp=offer))
        self.assertEqual(params["version"], "v3")
        self.assertIn("tungsten diselenide", params["prompt"])
        self.assertFalse(params["includeStartupContext"])
        self.assertIn("Agentic Flake Searcher", params["prompt"])
        self.assertIn("XY stage", params["prompt"])
        r.audio_event("sdp", {"sdp":"answer"})
        self.assertEqual(messages, ["ready"])
        r.audio_event("started", {})
        self.wait(lambda: len(messages)==2)
        self.assertIn("answer", messages[1])
        sock.sendTextMessage("live")
        self.wait(lambda: b.live)
        self.assertFalse(r.busy)
        r.audio_event("item/started", dict(item=dict(type="transcriptSegment", role="user", id="abc")))
        r.audio_event("item/transcript/delta", dict(itemId="abc", delta="hello"))
        self.assertEqual(p.caption.text(), "hello")
        r.audio_event("item/completed", dict(item=dict(type="transcriptSegment", role="user", text="hello world")))
        r.audio_event("transcript/done", dict(role="assistant", text="Hi"))
        self.assertIn("hello world", p.log.toPlainText())
        self.assertEqual(p.entry.text(), "unsent draft")
        self.assertEqual(self.rpc.call_count, 1)
        self.listen.assert_not_called()
        self.mic.assert_not_called()
        self.speak.assert_not_called()
        sock.close()
        self.wait(lambda: not r.realtime)
        self.assertFalse(p.hands_free.isChecked())

    def test_spoken_tab_round_trip_keeps_voice(self):
        p = self.p
        p.hands_free.click()
        b = self.r.browser_voice
        b.page = Mock()
        b.receive(b.page, "browser")
        for name, target in (("Stage", p.host.manual_tab), ("Find", p.host.A_Eye_Tab),
                             ("Train", p.host.ai_tab), ("Scan", p.host.autoscan_tab), ("Agent", p)):
            b.receive(b.page, "final Switch to the "+name+" tab.")
            QTest.qWait(20)
            self.assertIs(p.host.tab_widget.currentWidget(), target)
            self.assertIs(self.r.browser_voice, b)
            self.assertTrue(b.live)
        self.assertFalse(p.host.manual_tab.motion_controller.ser.writes)

    def test_one_call_survives_stage_connection_and_tabs(self):
        from flake_searcher.native_tools import NativeTools
        p, r = self.p, self.r
        host, stage = p.host, p.host.manual_tab
        mc, stage.motion_controller = stage.motion_controller, None
        r.tools = NativeTools(r)
        p.entry.setText("keep my draft")
        p.hands_free.click()
        b = r.browser_voice
        self.assertIn(b"const expert=false", b.html)
        b.page = Mock()
        b.receive(b.page, "browser")
        r.share_area = p.travel.view_key()
        b.receive(b.page, "final Hello")
        r.from_codex(dict(id=3, result=dict(turn=dict(id="a"))))
        host.tab_widget.setCurrentWidget(stage)
        QTest.qWait(10)
        self.assertIsNone(r.share_area)
        self.assertTrue(host.end_call.isVisible())
        self.assertIs(r.browser_voice, b)
        self.assertTrue(r.browser_speech)
        r.done("Still here.")
        self.assertIn("Still here.", b.page.sendTextMessage.call_args.args[0])
        stage.combo_connect_M.addItem("COM3")
        stage.combo_connect_M.setCurrentText("COM3")
        with patch("flake_searcher.agent_port.verified_controller", return_value=mc) as verify:
            stage.push_connect_M.click()
            verify.assert_called_once_with("COM3")
        host.tab_widget.setCurrentWidget(host.ai_tab)
        QTest.qWait(10)
        b.receive(b.page, "final And now?")
        self.assertEqual(self.rpc.call_args.kwargs["threadId"], "fixture")
        prompt = self.rpc.call_args.kwargs["input"][0]["text"]
        self.assertIn("tab Train, stage ready", prompt)
        self.assertIn("reference changed", prompt)
        self.assertTrue(prompt.endswith("And now?"))
        self.assertNotIn("COM3", prompt)
        self.assertEqual(p.entry.text(), "keep my draft")
        self.assertIsNone(p.voice_motion.source())
        self.assertTrue(r.tools.call("move_stage", {"direction":"left"})["isError"])
        for tab in (host.A_Eye_Tab, host.autoscan_tab, p, stage):
            host.tab_widget.setCurrentWidget(tab)
            QTest.qWait(10)
            self.assertIs(r.browser_voice, b)
            self.assertTrue(host.end_call.isVisible())
        self.open.assert_called_once()
        self.assertFalse(mc.ser.writes)
        host.end_call.click()
        self.assertFalse(r.realtime)
        self.assertFalse(p.hands_free.isChecked())
        self.assertTrue(host.hands_free.isVisible())
        self.assertFalse(host.end_call.isVisible())

    def test_expert_and_hidden_window(self):
        p = self.p
        p.host.expert.setChecked(True)
        p.hands_free.click()
        b = self.r.browser_voice
        self.assertIn(b"const expert=true", b.html)
        b.page = Mock()
        b.receive(b.page, "browser")
        p.host.tab_widget.setCurrentWidget(p.host.manual_tab)
        self.assertTrue(self.r.realtime)
        p.host.hide()
        self.assertFalse(self.r.realtime)
        self.assertTrue(b.closed)

    def test_access_failure_and_cancel_preserve_draft(self):
        self.p.entry.setText("unsent")
        self.p.hands_free.click()
        self.r.audio_event("error", dict(message="private error detail"))
        self.assertNotIn("private error", self.p.log.toPlainText())
        self.assertIn("live audio unavailable", self.p.log.toPlainText())
        self.assertEqual(self.p.entry.text(), "unsent")
        self.assertIsNone(self.r.browser_voice)
        self.assertFalse(self.r.realtime)
        self.listen.assert_not_called()
        self.mic.assert_not_called()

    def test_startup_diagnostic_does_not_guess_firmware_or_account_failure(self):
        self.p.hands_free.click()
        b = self.r.browser_voice
        b.page = Mock()
        b.receive(b.page, "startup-network")
        self.assertIn("recognition service", self.p.log.toPlainText())
        self.assertFalse(self.r.realtime)
        self.listen.assert_not_called()

    def test_paused_recognizer_keeps_typed_replies_in_one_conversation(self):
        p, r = self.p, self.r
        p.hands_free.click()
        b = r.browser_voice
        b.page = page = Mock()
        b.receive(page, "browser")
        b.receive(page, "listening-gap")
        b.receive(page, "paused-network")
        b.receive(page, "final stale phrase")
        self.rpc.assert_not_called()
        self.assertIsNone(p.voice_motion.source())
        self.assertTrue(b.paused)
        p.entry.setText("Can you still hear my typed message?")
        p.entry.returnPressed.emit()
        self.assertEqual(self.rpc.call_args.kwargs["threadId"], "fixture")
        r.done("I received your typed message.")
        self.assertIn("your typed message", page.sendTextMessage.call_args.args[0])
        self.assertIn("paused", p.hint.text())
        b.receive(page, "listening-resumed")
        self.assertFalse(b.paused)
        self.assertIs(p.voice_motion.source(), b)
        b.receive(page, "end")
        self.assertFalse(r.realtime)

    def test_browser_speech_only_final_interrupt_and_end(self):
        p, r = self.p, self.r
        p.entry.setText("keep this draft")
        p.hands_free.click()
        b = r.browser_voice
        b.page = page = Mock()
        b.receive(page, "browser")
        self.assertTrue(r.browser_speech)
        b.receive(page, "draft stop")
        self.assertEqual(p.caption.text(), "stop")
        self.rpc.assert_not_called()
        b.receive(page, "final Please explain monolayer tungsten diselenide")
        self.assertEqual(self.rpc.call_args.args, (3, "turn/start"))
        self.assertEqual(self.rpc.call_args.kwargs["input"][0]["text"], "Please explain monolayer tungsten diselenide")
        r.from_codex(dict(id=3,result=dict(turn=dict(id="first"))))
        r.from_codex(dict(method="item/agentMessage/delta",
                          params=dict(threadId="fixture", turnId="first", delta="It is a material.")))
        self.assertIn("It is a material.",page.sendTextMessage.call_args.args[0])
        r.tools = Mock()
        b.receive(page, "final Actually tell me a joke")
        self.assertEqual(self.rpc.call_args.args, (5, "turn/interrupt"))
        r.from_codex(dict(method="turn/completed",params=dict(threadId="fixture", turn=dict(id="first",status="interrupted"))))
        self.assertEqual(self.rpc.call_args.args, (3, "turn/start"))
        self.assertEqual(self.rpc.call_args.kwargs["input"][0]["text"], "Actually tell me a joke")
        r.from_codex(dict(id=3,result=dict(turn=dict(id="second"))))
        r.tools.review_token = None
        r.done("A joke.")
        self.assertIn("A joke.",page.sendTextMessage.call_args.args[0])
        self.assertEqual(p.entry.text(),"keep this draft")
        b.receive(page, "end")
        self.assertFalse(p.hands_free.isChecked())
        self.assertEqual(self.rpc.call_count,3)
        self.mic.assert_not_called()
        self.listen.assert_not_called()
        self.speak.assert_not_called()

    def test_live_opt_in_from_browser_default(self):
        self.p.hands_free.click()
        b = self.r.browser_voice
        self.assertFalse(b.direct)
        self.assertIn(b"const liveAvailable=true", b.html)
        b.page = Mock()
        self.rpc.assert_not_called()
        b.receive(b.page, "v=0\r\nfixture")
        self.assertTrue(b.direct)
        self.assertEqual(self.rpc.call_args.args, (6, "thread/realtime/start"))

    def test_failure_redacts_details_and_reports_phase(self):
        p, r = self.p, self.r
        p.voice.waveform = "live"
        p.hands_free.click()
        r.browser_voice.offer = "test"
        r.audio_event("error", {"message": "unexpected status 403 Forbidden: secret-session-value"})
        log = p.log.toPlainText()
        self.assertIn("during call setup",log)
        self.assertIn("HTTP 403",log)
        self.assertNotIn("secret-session-value",log)
        self.assertFalse(r.realtime)
        self.rpc.assert_called_once()
        self.listen.assert_not_called()

    def test_explicit_browser_for_every_connected_model_and_independent_voice(self):
        from flake_searcher.provider_controls import OPENAI, CLAUDE, DEEPSEEK, OLLAMA, PROVIDERS
        p, r = self.p, self.r
        with patch.object(p, "account_action"):
            for provider in (CHATGPT, CLAUDE, OPENAI, DEEPSEEK, OLLAMA):
                with self.subTest(provider=provider):
                    p.provider.setCurrentIndex(provider)
                    p.transport.signed_in = True
                    p.api_key = "synthetic"
                    p.catalog_ready([dict(id="test-model", checked=True, effort=[], tools=True, vision=True)])
                    r.identity, r.active, r.proc = r.current(), True, Mock()
                    r.claude = provider in (CLAUDE, DEEPSEEK)
                    r.thread = None if r.claude else "thread"
                    self.assertEqual(p.voice.waveform_mode(p), "browser")
                    p.hands_free.click()
                    b = r.browser_voice
                    self.assertFalse(b.direct)
                    self.assertIn(PROVIDERS[provider].encode(), b.html)
                    self.assertIn(b"const direct=false", b.html)
                    self.assertIn(b"Start browser speech", b.html)
                    b.page = page = Mock()
                    if provider == CHATGPT:
                        b.receive(page, "voice Local English Test")
                    self.assertEqual(p.voice.browser_voice_name, "Local English Test")
                    b.receive(page, "browser")
                    b.receive(page, "final tell me something")
                    if r.claude:
                        self.assertIn(b'"type": "user"', r.proc.write.call_args.args[0])
                    else:
                        self.assertEqual(self.rpc.call_args.args, (3, "turn/start"))
                    p.hands_free.click()
                    self.assertTrue(b.closed)
            p.voice.waveform = "standard"
            p.voice.speaker = 3
            p.voice.route = dict(provider="ollama")
            p.provider.setCurrentIndex(CLAUDE)
            self.assertIsNone(p.voice.route)
            self.assertEqual(p.voice.speaker, 3)
            self.assertEqual(p.voice.waveform_mode(p), "standard")
        self.listen.assert_not_called()

    def test_claude_streams_safe_text_and_handles_interruption_without_turn_id(self):
        p,r = self.p,self.r
        r.claude = True
        r.thread = None
        r.tools = Mock(review_token=None, display=None)
        p.hands_free.click()
        b = r.browser_voice
        b.page = page = Mock()
        b.receive(page, "browser")
        b.receive(page, "final hello")
        def chunk(kind, text, parent=None):
            r.from_claude(dict(type="stream_event", parent_tool_use_id=parent, event=dict(
                type="content_block_delta", delta=dict(type=kind, text=text))))
        chunk("thinking_delta","private")
        chunk("text_delta","nested", "tool")
        chunk("text_delta","First words")
        self.assertIn("First words", p.log.toPlainText())
        self.assertNotIn("First words", p.log.completed_text())
        self.assertNotIn("private", p.log.toPlainText())
        self.assertNotIn("nested", p.log.toPlainText())
        b.receive(page,"final different question")
        self.assertTrue(r.cancelling)
        self.assertNotIn("First words", p.log.toPlainText())
        r.from_claude(dict(type="result",subtype="error"))
        self.assertEqual(r.question, "different question")
        chunk("text_delta","new reply")
        r.from_claude(dict(type="result",subtype="success",result="new reply"))
        self.assertEqual(p.log.toPlainText().count("new reply"),1)
        self.assertEqual(r.recent, [dict(user="different question",assistant="new reply")])

    def test_typed_reply_streams_and_reconciles_once_without_losing_interleaved_lines(self):
        p,r = self.p,self.r
        r.ask("hello")
        r.turn = "t"
        def send(text, turn="t"):
            r.from_codex(dict(method="item/agentMessage/delta", params=dict(
                threadId="fixture", turnId=turn, delta=text)))
        send("wrong turn","stale")
        send("First <img src='file:///private/test'>")
        self.assertIn("First <img", p.log.toPlainText())
        self.assertNotIn("wrong turn", p.log.toPlainText())
        self.assertNotIn("<img ",p.log.toHtml())
        p.line("App","Keep this status.")
        send("\nSecond")
        # A 33 ms paint timer can miss a fixed 60 ms sample under Windows
        # scheduling load. Require the intermediate text before sending done.
        self.wait(lambda: "Second" in p.log.toPlainText())
        self.assertIn("Second", p.log.toPlainText())
        self.assertFalse(r.recent)
        r.done("**Final** answer.")
        QTest.qWait(50)
        text = p.log.toPlainText()
        self.assertNotIn("First <img",text)
        self.assertNotIn("Second",text)
        self.assertIn("Keep this status.",text)
        self.assertEqual(text.count("Final answer."),1)
        self.assertEqual(r.recent, [dict(user="hello",assistant="**Final** answer.")])

    def test_live_assistant_captions_are_replaced_once(self):
        self.p.policy.strategy.setCurrentIndex(0)
        self.p.voice.waveform = "live"
        self.p.hands_free.click()
        r = self.r
        self.assertIn(b"const managed=false", r.browser_voice.html)
        item = dict(id="assistant-speech", type="transcriptSegment", role="assistant")
        r.audio_event("item/started", dict(item=item))
        r.audio_event("item/transcript/delta", dict(itemId=item["id"], delta="A spoken"))
        self.assertIn("A spoken", self.p.log.toPlainText())
        r.audio_event("item/completed", dict(item=dict(item,text="A spoken answer")))
        self.assertEqual(self.p.log.toPlainText().count("A spoken"),1)
