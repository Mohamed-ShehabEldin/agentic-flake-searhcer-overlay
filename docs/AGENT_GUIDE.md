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
- “Can you do a scan?” proposes smart zigzag. Say “8 by 6” for a fixed
  grid instead. During a scan ask about this row,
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

## Try four fields first

1. Say **“Start a scan.”** Agent uses the detector or pair already loaded in
   Find. If none is loaded it asks what to look for. Say “graphene gate”,
   “thin hBN” or “photos only”. A named target uses the lowest matching
   bundled starter for that scan. Find keeps its original selection.
   Check the actual objective yourself. Say “100x” to change the suggestion.
   If a detector is missing, choose a trusted file or train one.
2. Check the plan in chat. Smart zigzag starts at the current position
   with X +10 and Y −10 steps at 0.1 rev/s. Say “15 steps” or “slower”,
   or use **Edit** for different X and Y spacing or a different folder.
   **Connect stage** appears if needed. Check axis directions and clearance.
3. **Try 2 × 2** previews four fixed fields using the proposed pitch and
   detector. Check the travel, then click **Confirm and start scan**.
   This trial moves the stage and saves images. It does not test boundary
   recognition. A one-row or one-column plan stays that narrow.
4. Read **Trial review**. The app matches landmarks locally. A shift below
   15% of the view can suggest a roughly 20% larger step interval, and
   above 75% a smaller interval. Say **“try suggestion”** to preview a
   second trial, **“more overlap”** for smaller steps or **“retry”**.
   A frozen or low-detail view can prevent an estimate. Check the camera,
   stage and images before proceeding. These are estimates of image shift,
   never a calibration or proof of flake identity.
5. Say **“full scan”**. The app restores smart zigzag or your original grid
   from the **current position**. Check the displayed coordinates. To return
   first, ask “to where the scan began” and review that move separately.
   For smart zigzag, choose **Preview chip**, sample bare substrate, then
   review the signed pitch, folder and travel limits (initially 200 X and
   100 Y steps). Click **Start smart scan** after confirming. One full
   non-chip frame (less than 2% chip) ends a pass by default. Increase the
   empty-frame count for a gap. The return pass respects the start line.
   [Read how the boundary and travel limits work](SMART_SCAN.md).

The trial and proposals run locally with every provider. Connected assistants
can discuss the numeric trial report. The report contains no pixels or
folder paths. Each new run defaults to its own folder under
`~/Agentic Flake Searcher/scans`. Use the link in chat to inspect all frames.
If a start button expires, say “review plan” while the draft is still open.
A spoken “yes” never starts the scan.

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
