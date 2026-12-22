# Talk to an agent inside Flake Searcher

This is an experimental feature in the source test branch. The published
installer does not include it. Start with a simulated stage or a disconnected controller.

1. Start this checkout with the [development instructions](DEVELOPMENT.md). Open **Agent**.
2. Connect the provider and select a specific model. Choose **Actions → Start in-app agent**.
   Switching modes clears the existing conversation. The bottom menu now says **In-app agent**.
3. Ask a question in your own words. You can change topics, ask for an explanation,
   ask the agent to inspect readings or revise a plan. Check the actual preview
   before approving anything. A reply can be wrong even when it sounds confident.
4. Choose **Clear** for a fresh session. Choose **In-app agent → End in-app agent**
   to return to the usual controls. On a shared PC sign out of the provider and browser.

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
happen in one exchange. The runtime has a finite context. Switching providers, models
or modes, cancelling an active request, a timeout or a process failure ends the session.
There is no automatic provider switch or replay of a physical command. Save important
notes locally and explicitly share them again when starting over.

For local Ollama, a successful tool call gives the model up to five more minutes
to respond, capped at ten minutes total per turn. **Cancel** ends the request.
This never extends movement approvals. If a preview expires while the model
works, check the stage and request a fresh preview before taking action.

## What can happen on the PC?

- The runtime can request current Stage, detector and scan readings. A controller
  acknowledgement does not establish that the sample moved.
- On a vision-capable model, review each requested microscope frame or display image.
  **Desktop view includes other windows on that display.** Cancel if anything private
  is visible. The approved image can remain in the provider's context.
- Ask for the notebook to share edited notes, review code, summarize numeric CSV
  columns locally or save a text report. Check the contents before **Use in chat**.
  General desktop clicks, shell commands, background screen streaming and arbitrary
  filesystem access are unavailable in this mode.
- The runtime can prepare and revise moves, axis tests and scan settings.
  Distance edits preserve the speed for the same motor. Speed changes use a separate
  action. Check the actual signed step count and rev/s in the app.
  A request to run opens a local review. **Run now** forwards one current proposal
  to the usual controls. Additional setup, the second motor or a smart scan chip
  preview may need another decision. Declining blocks further changes in that turn.
  Expired or changed proposals need fresh review. Other workflows, including
  detector selection and training, can be offered as on-screen controls.
- **Stop** and **Esc** work locally. Keep the physical disconnect accessible.
  An in-flight command can finish. Never depend on a cloud response or speech for stopping.

## Voice

The mic dictates into the input box. The waveform starts conversation.
[Voice and dictation](AGENT_GUIDE.md#voice-and-dictation) lists available audio engines.
With headphones, optional interruption mode listens during playback and cuts it
when speech is recognized. Echo and recognition latency can interfere.

With **OpenAI API** in this mode and local-only recognition off, the waveform offers
experimental realtime audio through Codex. Only approve if you want continuous audio
sent to OpenAI and understand separate billing. The realtime service controls its
audio model. The selected text model does not determine the voice. Tap the waveform
again or leave the tab to stop. Ending live audio ends that session. Movement still
requires on-screen review. In our browser-login test Codex required an API key
for realtime. No live paid audio session has been verified.

## Evidence and limits

The in-app Codex test used a simulated controller and an image of simulated controls.
The agent retained a sample name over a tangent, revised distances, compared settings
to a screenshot, and respected a declined jog. A small local Qwen 3.5 4B model made
unrequested edits in repeated testing. Use it only with simulated data for now.
Claude Code exchanged tools and preserved history against a simulated service.
Live Claude and DeepSeek quality through this new path remains unverified.
See [the automated boundary tests](../tests/test_native_runtime.py) for what is
checked independently of a provider. Software checks cannot verify your microscope.
