# A supervised search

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
these rules. For open-ended conversation use **Actions → Offline model
downloads** while online. Install and start [Ollama](https://ollama.com/download),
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
