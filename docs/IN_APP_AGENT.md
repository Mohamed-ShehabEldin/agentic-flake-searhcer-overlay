# Talk to an agent inside Flake Searcher

Available since Agentic Flake Searcher v0.5.0. Start with the stage disconnected.

1. Launch the app with **Start Agentic Flake Searcher.cmd** on Windows or the
   **.command** launcher on Mac. Open **Agent**. [Update an older installation](../README.md#update-or-go-back-to-an-older-version).
2. Connect the provider and select a model. The in-app agent starts automatically.
   **Shortcuts** opens optional controls and settings. It was labelled
   **In-app agent** in v0.5.2 through v0.5.9. Stay in the same chat during scans.
   On v0.5.0 and v0.5.1, choose **Actions → Start in-app agent** once.
3. Ask a question in your own words. You can change topics, ask for an explanation,
   ask the agent to inspect readings or revise a plan. Check the actual preview
   before approving anything. A reply can be wrong even when it sounds confident.
4. Choose **Clear** for a fresh session. On a shared PC sign out of the provider and browser.

**Expert** and **Shortcuts** keep the same conversation. Use the same chat
to inspect a field, ask about results or revise a scan. Selecting the same
model again preserves the thread. Changing provider or model starts fresh.
The **Offline guide** remains available without an account.

Ask for a specific side or corner to preview navigation. For one pass, specify
whether to stop at the first chip edge or continue to a whole off-chip field.
A smart zigzag normally turns after one whole off-chip field. Increase the
count to bridge a short gap. Smart Framing targets 15% overlap.
Use Expert to change the target or turn framing off for fixed spacing. Check the
first direction, turn rule, limits and detector in the preview. You can undo
and redo plan edits. This cannot reverse physical travel.

## Hands-free Agent

With the waveform running, try “load thin hBN at 5x”, “check this view”,
“check focus”, “scan status” or “where is flake two?”. The default
[Hands-free · Direct](AGENT_GUIDE.md#hands-free-agent) works with the stage
offline. Review adds a spoken confirmation for detector changes.

## Moving by voice

Start the waveform with B, C or D. When a reset is safe, say “connect stage” in Direct.
Say “read stage settings”, then “set up motion” or “check motor directions”
to measure both axes from the live view. After checking the travel area,
say “The path is clear” in Direct. “Set up motion to check direction”
also opens the camera check. A plain “yes” leaves the review pending.
The review closes after two minutes. If it expires, say “check directions”
to open a new review. Late confirmations cannot start the old test.
The controller jog and camera check have separate distances. The camera
check uses up to 1,000 steps per axis at the current Stage speeds. Review mode uses a displayed clearance code.
You can also choose **Connect stage** or
[Set up motion…](AGENT_GUIDE.md#hands-free-xy). Ask in ordinary language.
“Could you do just the first row, eight pictures across?” can produce a grid
proposal. “Actually make that six” can revise it. Verify the latest route in
Agent or the browser before saying its code. No model tool can approve travel.
Direct mode can start bounded local commands using the prefix on the XY button.
The offline guide recognizes a smaller set of phrases.

## Which agent runs?

| Selected connection | Process handling the conversation | Requirements |
| --- | --- | --- |
| ChatGPT | [Codex App Server](https://developers.openai.com/codex/app-server/) | Browser sign-in and a specific available model. First-time setup installs Codex. |
| OpenAI API | Codex App Server with session-only API authentication | Codex installed and a compatible model with API access. |
| Claude API | [Claude Code](https://code.claude.com/docs/en/headless) | Install Claude Code locally. Connect with a funded API account. |
| DeepSeek API | Claude Code using [DeepSeek's Anthropic-compatible endpoint](https://api-docs.deepseek.com/guides/anthropic_api) | Install Claude Code locally. Select a compatible DeepSeek model. |
| Ollama | Codex App Server using [Ollama](https://docs.ollama.com/integrations/codex) for inference | Install both runtimes and a local tool-capable model. This uses an additional loopback service with a 16,384-token context and cloud disabled. It needs free memory. |

These are the integrations in this checkout. The consumer chat apps can offer different
tools, voices and account entitlements. Claude Code and Codex run with limited tools.
API usage can cost money, including multiple calls during a single exchange.
The built-in **Offline guide** remains a separate, deterministic option.

The runtime receives ordinary conversation directly and chooses its own tool calls,
retries and follow-up questions. The app supplies lab context, available tools,
a local Stop handler and instrument validation. Multiple readings and revisions can
happen in one exchange. The runtime has a finite context.

## Interrupting, saving and resuming

**Stop motion** and **Stop scan** keep the call connected. **End voice** ends
the call. See [what each control stops](AGENT_GUIDE.md#what-each-control-stops).

- **Cancel reply** interrupts a text reply and withdraws its local proposals. When the runtime
  confirms the interruption, keep chatting in that thread. Use **Stop** to halt a scan
  or motor travel. Cancelling a reply does not undo an executed command.
- To correct an ordinary reply while the agent is thinking, type the change and press
  **Enter**. The app withdraws the old approval and sends the unchanged correction
  after the runtime confirms cancellation. You can still revise a current draft.
  During stage travel, use **Stop**. If your message stays in the box, check the
  current state before submitting it. Expert shows the individual tool calls.
- For continuity across restarts, open **Shortcuts → Saved chats · new, resume or delete…**
  and choose **New saved conversation** before beginning. This replaces the current chat.
  Sign in again with the same provider and choose the same model to reopen a saved chat.
  The next message resumes the last checkpoint through Codex thread resume or Claude
  Code session resume. The app clears old approvals and never repeats a request on its own.
  A checkpoint contains completed visible text and the runtime’s own session log,
  which can include tool results, unfinished historical turns and approved images.
  The provider can compact or truncate its own context. Runtime version changes can
  prevent recovery. A checkpoint failure leaves the previous copy in place.
- **Use a private OS account.** Saved chats are unencrypted files under
  `Agentic Flake Searcher/conversations`. Anyone using that OS account can reopen
  them with another account on the same provider and model. The app does not copy
  login files. Never paste secrets in messages. Clear closes a saved chat. Reopen
  the menu and select Discard to delete its local checkpoint. Ordinary chats remain
  temporary. Saved chats use standard voice and dictation, with realtime disabled.
- In an ordinary temporary chat, after a timeout, lost process or failed cancellation, the next text message to the same
  model includes recent completed exchanges as historical context. Recovery keeps at
  most 12 text pairs and 12,000 characters in memory, with limits of 2,000 characters
  per user message and 3,000 per assistant answer. It excludes unfinished requests,
  image attachments, tool calls and approvals. A reply may still mention image contents.
  Verify current readings before continuing. Switching accounts or models or
  choosing **Clear** forgets this history. There is no automatic command replay.
- For another day, choose **Shortcuts → Save conversation…** to review and save
  visible text locally. Choose **Open notes or files…**, open the file, keep the relevant
  part and select **Use in chat**. The next text message includes the reviewed excerpt.
  Remove personal data and check which provider will receive it. This is optional,
  with no automatic transcript file for temporary conversations.

For local Ollama, the status line shows startup, waiting for output, reasoning
or tool use and elapsed time. Streamed reasoning, reply text and successful
tool calls refresh a five-minute inactivity timer. The total limit is ten
minutes per turn. **Cancel reply** ends the request. A timeout before output can
occur during model loading or prompt processing. Check available memory and
try a smaller installed model with tools and vision if needed.
This never extends movement approvals. If a preview expires while the model
works, check the stage and request a fresh preview before taking action.

## What can happen on the PC?

- The runtime can request current Stage, detector and scan readings. A controller
  acknowledgement does not establish that the sample moved.
  In hands-free modes B–D you can ask which port and detectors are active
  together. Movement history counts acknowledged moves since the current
  connection, even if the coordinates returned to zero.
  In ChatGPT Live the panel shows a reading immediately. Its voice waits
  about 3.5 seconds for the rest of a question before reading the current
  values together. Stop and motion controls do not wait for this timer.
- **Find** runs on this PC. The agent can read detector settings and request
  counts without a popup. The agent sees bundled model labels and the type
  of a private model. It can offer a specific bundled detector for slot A or B.
  Check the label and approve the switch. Private filenames stay local.
- The image and Find result use the same microscope capture within a request
  while the field stays stationary. Each new question can get a fresh frame.
  In text chat review the image before sharing. Choose **Share once**, or tick the checkbox
  and choose **Allow for this chat** for subsequent requests from the same
  screen area. Anything covering the
  area can be shared. Use **Shortcuts → Stop sharing images**, leave
  Agent or clear the chat to end the grant. In Direct voice with Live Audio or Browser speech,
  the model can request one image per spoken turn without an extra click.
  Say “stop sharing” to restore reviews. See [hands-free sharing](AGENT_GUIDE.md#hands-free-agent).
  **Desktop view includes other windows on that display.** Hide sensitive content before the call. Cancel a review if anything private
  is visible. The approved image can remain in the provider's context.
- After a desktop image, the model can propose a location. Check the red
  circle before allowing a pointer move, single click or scroll. Each image allows one
  attempt within a minute. Click and scroll are experimental. They require a disconnected
  stage, a target outside this app, matching target pixels and a separate confirmation.
  Avoid other instrument controls and sensitive windows. A display can still change,
  and sending an event does not confirm its effect. OS permissions may be required. The model can offer plain text for the clipboard. Review it
  before replacing your clipboard. The app never gives the previous contents to the model.
- Ask for the notebook to share edited notes, compare up to eight selected text files,
  summarize numeric CSV columns locally or save a text report. Review before **Use in chat**.
  The agent can also offer a JavaScript calculation. Check its source before allowing
  it to run in a separate Qt engine with no application bindings and a four-second
  timeout. Shell access, arbitrary file management and general typing are unavailable.
- Direct checks eligible stage adapters in sequence. A connection request
  ends after verification. A first jog can start discovery without queuing
  a move. Ask why a connection failed for the last local check. Review mode
  provides manual selection. Opening a port can reset the controller.
  A verified greeting establishes neither absolute position nor axis orientation.
  For a [chip edge or corner](AGENT_GUIDE.md#find-a-chip-corner), the agent can
  prepare the existing local camera-guided search. Confirm directions first.
  Review the substrate and limits in the chip preview before starting.
- The runtime can prepare and revise moves, axis tests and scan settings.
  In v0.5.15, a fresh axis test uses each motor’s Stage distance
  (initially 6,000 steps). Verify clearance before approving each motor.
  Asking for Stage distances or revising a previous draft can propose larger
  values. The manual controls stay unchanged. An expired review needs a new preview.
  Distance edits preserve the speed for the same motor. Speed changes use a separate
  action. Check the actual signed step count and rev/s in the app.
  A request to run shows a review in chat. Choose the labelled action or **Decline**.
  Approval covers one current proposal. Additional setup, the second motor or a smart scan chip
  preview may need another decision. Declining blocks further changes in that turn.
  Expired or changed proposals need fresh review. Other workflows, including
  detector selection and training, can be offered as on-screen controls.
- During an agent execution request the runtime waits up to 30 seconds for the jog result.
  If a reply fails, the app closes the port and reports the command phase and confirmed
  steps. The last command may have moved the stage without returning a complete reply.
  Check the actual position before reconnecting. Never automatically repeat the remainder.
  It can investigate the result and propose a further step. Each operation needs approval.
  Detector checks show the annotated picture here. Training Help uses the current native thread for
  read-only advice from review counts. You retain control of labels and model selection.
- After consent, the agent can look up earlier scan summaries and show a clickable local
  folder link. Custom model names, paths and previous coordinates stay out of that tool.
- **Stop** and **Esc** work locally. Keep the physical disconnect accessible.
  An in-flight command can finish. Never depend on a cloud response or speech for stopping.

## Personal stop phrases

Type **When I say red kettle, you stop**. Wait for the app to confirm,
then use **List stop phrases** to check or **Clear stop phrases** to forget
them. Phrases are shared across chats in this app until cleared or the app
exits. Choose something distinctive. The phrase must start the submitted
message or recognized utterance, as whole words. For example, “Red kettle!
Go back” requests a stop and ignores the return instruction. Request a return
separately after checking the position.

The dictation mic only edits a draft. Hands-free mode needs a listening
microphone. Realtime mode checks the completed user transcript, after audio
has gone to the provider. Recognition can be late or wrong. Keep the physical
stop accessible.

## Watch a scan

Keep the same in-app conversation before, during and after a scan. The menu
is **Shortcuts**. You can ask for elapsed time, pass counts and
candidate counts without enabling automatic updates. The agent can offer a
slowdown or alerts during a scan. For an urgent stop, use **Stop scan** or
**Esc**. Wait for motion to finish before requesting a return to the scan
start or a numbered candidate. Check and approve each return. The app uses
the recorded field position from the most recent scan on the same connection
with unchanged Z. Several regions can share a field and overlap can count a
flake more than once. The start position is a corner only if you began there.
In v0.5.13, ask which field contains a numbered candidate
before deciding to return. The agent can read the recorded field and start
in controller steps without moving. For example, if the first field has two
regions, candidate 2 is still in that field.

Start the scan, return to Agent and choose **Shortcuts → Watch this scan…** or ask
the agent to monitor it. Enter the scientific objective and approve counts or, on
vision-capable models, detector overlays. The app samples the running scan while
Agent is visible, at most ten updates per approval with at least 15 seconds between
requests. These requests can cost money. It skips busy periods and intermediate
frames. An overlay can be older than the current position. The model can read
measurements during these updates. Changing settings or starting motion is blocked.

**Stop AI updates** ends sampling and leaves the scan running. A request already
sent can still finish. Leaving Agent, stopping or replacing the scan or clearing
the chat ends sampling. For every detection, use the separate local Flake alerts.

## Voice

The white mic dictates into the input box. In temporary chats the waveform starts
the selected audio engine. Automatic uses signed-in ChatGPT Live Audio,
local speech with Ollama or Offline guide and Browser speech with other
online providers. Live Audio sends continuous audio to OpenAI, including
spoken codes. Obtain everyone’s consent before starting.
For Browser speech, allow microphone access if prompted. Enable Expert before starting to choose a language and reply voice.
**Test speaker** plays a sample with the microphone off. Select **Start browser speech**
for automatic spoken replies. Say “mute replies” or uncheck **Speak replies** to read silently.
Say “speak replies” to restore audio.
If you see **Check audio**, look for the specific reason in Agent.
A temporary recognition interruption can restart listening within the same call.
It cancels pending speech and hands-free travel access.
The browser may send audio to its recognition service even with a local
model. The waveform starts the call. Only completed phrases go to the
selected text model. Agent displays assistant text as it arrives and replaces
the draft with the formatted answer. The browser reads it aloud in short
segments when a local voice is available. If prompted, choose **Enable sound**.
Keep the browser tab open. The call continues across tabs. Use **End voice**
in the header or tap the waveform again to finish.

With a ChatGPT sign-in, **Start ChatGPT live audio** on the Expert page
supports conversation across languages without choosing a recognition locale.
You can also choose it in [Voice and dictation](AGENT_GUIDE.md#voice-and-dictation).
Starting live audio opens a WebRTC
session through Codex and sends microphone audio to OpenAI after connection
and browser permission. This experimental path depends on account access.
All four modes use ChatGPT Live audio during a live call. In B–D the
app checks instrument requests and sends the result or completed answer
to a second ChatGPT Live connection for speech. Both connections may
count toward account usage. The second has no microphone or lab tools.
Its outgoing audio track carries only browser-generated silence. Each
reply is a separate request to read quoted text on this second connection.
The voice may rephrase the text. Check exact settings on the panel.
The browser plays only that connection and displays the app's captions.
If spoken updates fail, check the Agent panel for the actual result.
Switching modes requires an explicit choice. Only final user speech from the current session in B, C or D can enter spoken review. Model tool calls cannot approve travel.

With headphones, optional interruption mode listens during playback and cuts it
when speech is recognized. In a native text turn, an interruption cancels the
previous reply and sends the spoken correction only after cancellation is acknowledged.
Check the input box if cancellation fails. Echo and recognition latency can interfere.

With **OpenAI API**, choosing the provider's [speech service](https://developers.openai.com/api/docs/guides/text-to-speech/)
lets you select a spoken voice. Select **Use dictation and spoken replies** to apply these
engines to the waveform. With local-only recognition off, **OpenAI realtime API** in the
voice menu independently enables the experimental realtime path through Codex. Only approve if you want continuous audio
sent to OpenAI and understand separate billing. The realtime service controls its
audio model. The selected text model does not determine the voice. Tap the waveform
again or use **End voice** to stop listening. Ending live audio ends that session. Movement still
requires on-screen review. The earlier WebSocket transport required an API key in our browser-login test. A live OpenAI API trial was blocked by billing. DeepSeek synthesized
and transcribed a short synthetic clip. Claude can also use local or system audio.

## Evidence and limits

The in-app Codex test used a simulated controller and an image of simulated controls.
The agent retained a sample name over a tangent, revised distances, compared settings
to a screenshot, and respected a declined jog. A small local Qwen 3.5 4B model made
unrequested edits in repeated testing. Use it only with simulated data for now.
Claude Code preserved history after cancellation against a simulated service.
Live DeepSeek through Claude Code prepared a correct signed movement preview but
also described a Stage setting as pending. Live Anthropic model quality remains
unverified. See [the comparison procedure](AGENT_EVALUATION.md).
See [the automated boundary tests](../tests/test_native_runtime.py) for what is
checked independently of a provider. Software checks cannot verify your microscope.
