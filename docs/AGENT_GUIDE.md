# A supervised search

## Check and move from Agent

Choose a flake detector first, for example by asking “list models”. All of
these prompts work with the Offline guide and with a connected assistant.

- “Can you check the current window?” Choose **Check view locally**. Agent
  posts the marked microscope image and region count in chat. Click the
  picture to enlarge it. “Does it have any flakes?” uses that last check.
- “Move and check.” Answer “right”, for example. Review the proposed
  10-step jog and confirm direction and clearance. After the controller
  acknowledges the move the app waits half a second, then checks the new view.
  **Stop** also cancels a pending check. Verify that the camera refreshes
  quickly enough. Stage motion can look reversed in the image.
- “Check for the end of the row.” Sample bare chip in the preview and
  review the signed X pitch, travel limit and folder. This starts one X pass
  from here. “Did you find flakes in this row?” counts just that pass.
- “Can you do a scan?” opens a regular scan proposal. “A smart scan please”
  replaces it with a chip-guided proposal. During a scan ask about this row,
  the previous row or the latest view. The app reuses scan images.
- “Any extra flakes?” gives the change since your last scan-wide count,
  or from the start of this scan on the first request. Counts refer to
  candidate regions. The same flake can appear in overlapping views.
- “Show folders” or **Actions → Show local folders** gives clickable folders
  on this computer. Scan replies link to the actual output folder even if
  the next scan destination has changed. Keep other windows clear of the
  microscope capture area.

Chat previews stay in memory. The latest 12 can be enlarged. Clear chat
removes these links and previews. Detector images and folder paths stay
local unless you separately share an image or type a path into a message.

## Get flake alerts

Load a detector and say “Tell me out loud when you find a flake” or
“Notify me in chat whenever you find a flake”. You can also use
**Agent → Actions → Flake alerts**. Voice and chat gives a short spoken
test, then reads out detections even if you switch to the Scan tab. It
doesn't turn on the microphone. Choose **Chat only** for silent alerts.

Alerts cover the current scan from now on, or the next scan if idle. They
end with that scan. The app groups rapid matches over four seconds, posts
the latest marked view and links the scan folder. Speech waits for the
microphone or current utterance to finish. For listening only, leave
hands-free conversation off. A missing voice engine falls back to chat.

Say “Stop alerts” or click the alerts button to silence updates while
scanning continues. **Stop** alone requests a motion stop. Keep the scan
supervised and the microscope view clear. Keep the physical disconnect
accessible. Speech and visual detection can miss events.

All provider choices share these local commands. A connected assistant can
propose the same actions for other wording. Review proposals on screen.
Alert images stay local and generating alerts needs no provider request.

## Return to a detection

1. After a scan finishes or stops, ask “How many flakes were found?”
   Candidate regions are numbered in scan order. Multiple regions can share
   a view and overlap can count a flake twice. The stage returns to that
   field, without recentering the individual flake.
2. Say “go to the second found flake”, “now the third”, “next one” or
   “to where the scan began”. Check the X-then-Y route before starting.
   Only the latest scan in this session is retained. A reconnect or Z change
   blocks a return. Each return has a 20,000-step budget and a 60-second
   deadline, subject to completion of a command in flight.
3. For supervised hands-free use, enable **Actions → Voice returns for this
   scan** after verifying the whole travel rectangle. Enable the waveform
   and say **confirm return** after each readback. Anyone audible can confirm.
   This permission expires after 10 minutes, a new scan, manual movement,
   leaving Agent or clearing chat. Choose the same action to turn it off.

Teach an extra local stop command with “when I say oh shit you stop”.
Say the exact phrase on its own while listening. Use “list stop phrases” or
“clear stop phrases”. These shortcuts last until app exit. They never remove
the default stop commands. During a scan, the hands-free listener can still
receive a stop while a provider is busy. Recognition, microphone and speaking
delays make voice unsuitable as a physical emergency stop.

## Work offline

The **Offline guide** knows stage controls, numbered candidates, inventory
and training help. Say “list models”, “diagnostics”, “find the edge of the
chip” or “smart scan by full frame”. No download or account is needed for
these rules. For open-ended conversation use **Agent → Offline models** while online. Install and start [Ollama](https://ollama.com/download),
then download one model. Try [Qwen3-VL 4B](https://ollama.com/library/qwen3-vl:4b)
for text and approved photos. A smaller text-only option and larger vision
option are also available. Select Ollama in Agent and click Reload. Test
with Wi-Fi off before leaving the network. These downloads stay in Ollama.
Local model speed and accuracy depend on the computer. Test scan speed
again with your local model loaded. Cloud-tagged models are excluded.

On Mac, use **Actions → Require on-device speech** to disable the Apple
server fallback for this session. Install the OS speech language first.
If the language cannot run locally, typing still works. Check your Windows
speech language and microphone access on the lab PC.

## Help with training

The app checks local detector names and objectives. If none match, say
“yes” to browse for a trusted model or “no” for guided training. Prepare
one folder for each target and objective. Confirm labels before training.
Open **Training help** in the review for advice about your current labels
and held-out comparisons. It uses the same assistant. Its answers cannot
move hardware or change labels. Online providers receive the question,
recent chat, instrument and training summaries. No training photos or
file names are attached. “Diagnostics” describes local state. Live
application code and motor firmware cannot be rewritten by chat.
