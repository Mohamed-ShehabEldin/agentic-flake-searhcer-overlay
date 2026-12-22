# Use Flake Searcher from an existing agent

**Experimental in v0.5.0.** The agent you open owns the conversation, model,
reasoning, memory, voice and other tools. Flake Searcher supplies microscope tools
over a local Model Context Protocol (MCP) connection. The **Agent** tab's model
selector applies only to the built-in chat. Starting a link never switches your
external model, signs you in or imports a conversation.

## Start with the simulator

Use a source checkout with the app's dependencies and tests. In your trusted
agent's local **stdio** MCP settings, use an absolute path to the app environment's
Python as the command, and two arguments as shown below. Replace both example paths.
On Windows use forward slashes or escaped backslashes in JSON.

```json
{
  "mcpServers": {
    "flake": {
      "command": "/absolute/path/to/python",
      "args": ["/absolute/path/to/checkout/tools/agent_mcp.py", "--simulate"]
    }
  }
}
```

For Codex, the equivalent temporary server entry in TOML is

```toml
[mcp_servers.flake]
command = "/absolute/path/to/python"
args = ["/absolute/path/to/checkout/tools/agent_mcp.py", "--simulate"]
```

Each simulator process has its own offscreen app and fake controller. The image
shows a synthetic Stage panel. Read `stage`, `view` and `drafts`. Try asking
for a new two-axis test, correcting just one value and checking the draft against
the live readings. Change the task or ask a scientific question. Inspect the
tool trace as well as the answer. The simulator cannot confirm motion.

## Link a running copy instead

1. Start with the stage disconnected. Use a trusted agent
   on this computer with local stdio MCP support. Keep its own computer permissions
   restricted. Check what it sends to its provider.
2. Enable **Expert**. In **Agent**, use the **Offline guide** or switch to
   classic chat. Open **Link external agent** in the bottom menu and read the disclosure. Choose
   **Show Details** and copy the temporary command and argument list. Use these
   values for this session in your agent. Replace the simulator entry if present.
   Keep each argument separate. Keep the session address private.
3. Connect within five minutes. Approve the first instrument request in Flake
   Searcher only if you just initiated the connection. One client may connect
   for up to one hour. Remove the temporary entry when done.
4. Ask the agent to check the readings. It can read stage, detector, scan and
   trial data, recent session summaries, starter choices and pending drafts.
   Each `view` request requires review of the **actual screen crop**. Inspect it
   for unrelated windows or personal information before sharing.
5. A motor test, jog or scan change requires a local decision to display the
   proposed settings. Inspect the distances, speeds, directions, detector and
   clearance. The separate app controls remain responsible for any execution.
   A draft expires and can change. Ask for a fresh read whenever uncertain.
6. Choose **Disconnect external agent** in the menu or **Clear** to end the link.
   Agent's Stop action also ends it. Disconnecting alone does not stop a running
   instrument or delete information your external agent already received.

## Boundaries

The bridge has no tool to approve a motion, drive a serial port, run a shell,
save files, mark a direction verified or initiate a scan. **Other tools in
your agent have their own permissions.** Do not grant an agent independent
access to serial devices, credentials, unrestricted shell or desktop controls
that could operate the stage or click approvals. Keep local Stop and a physical
disconnect available. Test with a simulated controller before any lab use.

The Codex CLI was exercised with simulated instruments. Other MCP clients,
including Claude Code or a client running a local Ollama model, need their own
compatibility checks. A model API key alone does not supply a client. A client
may support text tools but lack images or voice. Provider costs and retention
policies apply. The built-in supervised chat and its speech settings are separate.

For repeatable comparison inputs, see the [developer evaluation guide](../AGENTS.md#repeat-the-same-conversation-inside-and-outside-the-app).
