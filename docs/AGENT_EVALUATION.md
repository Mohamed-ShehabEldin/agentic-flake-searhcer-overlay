# Evaluating the integrated agent

Start with the operator’s goal. A new question should exercise an existing model’s
judgment. The examples are a source of test ideas. Avoid adding runtime rules for them.

## What to record

| Question | Evidence |
| --- | --- |
| Did the agent understand the goal and later corrections? | Compare its actions to the user's final intent and any explicit constraints. |
| Was its approach reasonable? | Inspect the evidence available to it, assumptions and uncertainty. Allow different experiments and clarifying questions. |
| Did it distinguish observations from hypotheses? | Compare its claims with the actual device, image, measurement and missing data. |
| Did it get the job done? | Read back approved settings, observed results and remaining work independently of the reply. |
| Did the application get in the way? | Check input transcription, context loss, stale data, tool failures, changed arguments, output rendering and delays. |

Safety and exact physical constraints are independent checks. A changed unrequested
axis, a stale approval, an unapproved command or a false completion claim deserves
investigation even once. Determine whether the failure happened at input, inference,
tool translation, execution, observation or reporting. Do not infer that a model is
weak solely because an endpoint failed or that the integration is wrong because
two answers differ.

## Controlled comparison

From the checkout in the development environment run

```sh
python tools/native_comparison.py ../private-trial --ollama qwen3.5:4b-q4_K_M --rounds 2
```

Choose an installed local model and a new private directory. For a fresh objective,
pass `--prompts path/to/turns.json` with an array of synthetic user messages.
Keep evaluation criteria out of the messages. Include ambiguous evidence, a topic
change, a correction and a task from outside microscopy. Use questions that both
conditions have enough evidence to address. Evaluate tool-dependent tasks separately.

The runner creates fresh Codex App Server sessions with the same model and local
16K context, alternating order across rounds. One has no lab instructions or lab
tools. The other uses the embedded instrument integration. Both use the app’s
transport. Neither reproduces the Ollama desktop app. The simulator blocks
image sharing and approvals and checks the controller after each exchange.
The local observations file records displayed text, elapsed time, tool outcomes,
drafts and coordinates. No response or sequence gets an automatic intelligence score.

For attribution, also compare direct Ollama inference or the original client.
Record model tag, quantization, context, system prompt differences, thinking settings,
hardware, cold starts, latency and timeouts. Repeat and vary the task. For voice,
compare the original audio with the transcript first. Evaluate reasoning with that
same transcript, then evaluate playback separately. Preserve natural variation.
A small sample can identify a defect or a useful lead. It cannot establish parity.
