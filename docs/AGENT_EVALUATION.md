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

## Native checkpoint trial

In a source checkout with the test dependencies, run the following command with
an installed local model. Replace the provider with `chatgpt`, `openai`, `claude`
or `deepseek` and supply the exact available model for a live cloud trial. ChatGPT
uses browser login. API connections prompt for a key in a local terminal. Never
put credentials in the command. The trial makes two live turns and may incur charges.

```sh
python tools/native_restart.py ollama qwen3.5:4b-q4_K_M --live
```

The trial closes the runtime process and clears the panel after the first response.
It then reads the saved native checkpoint from a temporary folder and changes the
simulated X jog from 5 to 23 steps. Look for evidence the agent can distinguish
the old readings from the new measurements. Judge its scientific conclusions
separately. Different explanations are welcome. This checks a runtime restart,
not hardware operation, an OS crash or the durability of a provider account.

A signed-in Codex trial and a local Qwen 3.5 4B trial recovered the sample name
and reported the change with unchanged Y and speeds. The local model also inferred
optical tolerance from motor steps without calibration. A Claude Code protocol
trial used a simulated API and confirmed that the restarted process sent the
earlier question and answer. It cannot assess Anthropic model quality.

A paired Qwen 3.5 9B trial retained the specimen name through a tangent in both
conditions. With lab tools the model queried seven tools and took about 147 seconds
on the first question. Without them it took about 67 seconds. The embedded answer
later overstated evidence of stage drift. These are single observations. Repeat
with randomized order and additional objectives before drawing broad conclusions.
