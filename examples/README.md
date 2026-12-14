# Examples for a locked-down Claude Code setup

Four starting files for an F&O repository where Claude Code may, after
your administrators approve it, talk to the Dynamics 365 ERP MCP server.

| File | Copy to | What it does |
|---|---|---|
| [CLAUDE.md](CLAUDE.md) | `CLAUDE.md` at the repository root | Project rules Claude reads every session |
| [settings.json](settings.json) | `.claude/settings.json` | Permission rules Claude Code enforces |
| [erp-mcp-environments.json](erp-mcp-environments.json) | `.claude/erp-mcp-environments.json` | Tells the plugin's ERP guard which servers are sandboxes, and which may take writes |
| [mcp.example.json](mcp.example.json) | `.mcp.json` at the repository root, **only after approval** | The ERP MCP server connection |

JSON files can't hold comments, so the notes for each file are here.

> **Not a Microsoft-documented setup.** Microsoft documents connecting the
> ERP MCP server from Copilot Studio, Visual Studio Code and Microsoft
> Foundry. Claude Code isn't on the default Allowed MCP clients list. Using
> it is your own configuration, and it needs:
>
> 1. An app registration in Microsoft Entra ID for Claude Code.
> 2. That app's client ID added on **System administration > Setup >
>    Allowed MCP clients** in F&O, with Allowed set to true.
> 3. Approval from your F&O and security administrators.
> 4. A sandbox first: Tier 2 or higher, or a Unified Developer
>    Environment. Cloud-hosted environments aren't supported.
>
> The full steps are in [docs/safe-setup.md](../docs/safe-setup.md).

## CLAUDE.md

Change the model names, prefix and conventions to yours. The rules that
matter for MCP are the last four in "Rules for every task". They shape what
Claude tries to do, but they aren't enforced: the permission rules below
are.

## settings.json

Checked on 2026-12-02 against Claude Code's
[permissions documentation](https://code.claude.com/docs/en/permissions).
Run `/permissions` in Claude Code after copying it, to see the rules it
loaded.

What the rules do:

- **Deny:** edits under any `Metadata/` folder and to
  `erp-mcp-environments.json` (project and user copies); reading `.env` files,
  `.pfx` and `.pem` certificates and any `secrets/` folder; `git push`,
  `git commit` and `git reset`; `curl` and `wget`.
- **Ask:** running Python, `git checkout`, edits under `docs/`, and every
  ERP MCP tool that can change data (create, update, delete, set control
  values, click, save, invoke action).
- **Allow without asking:** read-only git commands and the ERP MCP tools
  that only search or read (find entity type, get metadata, find entities,
  find menu item, find actions).
- **Bypass mode is turned off** for this project
  (`disableBypassPermissionsMode`).

ERP MCP tools you don't list (opening, filtering and closing forms) follow
your normal permission mode, so Claude asks the first time.

Things to know:

- Rules are checked in the order deny, then ask, then allow. An allow rule
  can't override a deny or ask rule.
- `Edit(...)` rules cover every built-in tool that changes files. A
  `Write(...)` rule with a path doesn't match anything, which is why the
  original draft's `Write(Metadata/**)` became `Edit(Metadata/**)`.
- A deny or ask rule with one folder name, like `Edit(Metadata/**)` or
  `Read(secrets/**)`, matches that folder at any depth.
- Bash rules match the command text, so they aren't a security wall.
  `Bash(curl *)` stops `curl https://...` but not `/usr/bin/curl` or a
  script that downloads. For a real boundary, turn on Claude Code's
  sandboxing.
- MCP rules use `mcp__<server name>__<tool name>`. The server name here is
  `d365-erp-uat`, from `mcp.example.json`. If you rename the server, rename
  the rules too, or they won't match.
- When you do want Claude to change X++ code, move `Edit(Metadata/**)` from
  `deny` to `ask` for that piece of work.
- Want a production server for reading only? Use its own name, for example
  `d365-erp-prod`, and add its seven write tools
  (`mcp__d365-erp-prod__data_create_entities` and so on) to `deny`. Talk to
  your security team first.
  <!-- REVIEW: decide whether the repo should recommend any production connection from Claude Code at all. -->

## erp-mcp-environments.json

Declares each ERP MCP server for the ERP guard that comes with the plugin.
Writes are off for every server unless it is declared a sandbox with
writes on and the URL it names matches the server's actual URL. Then the
guard asks you to approve each write.

- `{"type": "sandbox", "writes": true, "url": "..."}`: writes possible,
  after a yes and your approval.
- `"sandbox"`: a read-only sandbox.
- `"production"`: read-only, and wins over any other declaration.
- Without this file, every server is read-only.
- Details, including the optional settings such as `$sensitiveFields`, are
  in
  [docs/safe-setup.md](../docs/safe-setup.md#switching-writes-on-for-a-sandbox).
- Put it in `.claude/` in the project, or in `~/.claude/` for every
  project.
- Only you edit it. The settings above deny Claude edits to both copies.

## mcp.example.json

- Replace `YOUR-UAT-ENVIRONMENT` with your sandbox host. The endpoint is
  the F&O base URL followed by `/mcp`.
- Replace `YOUR-ENTRA-APP-CLIENT-ID` with the client ID of the Entra app
  registered for Claude Code. A client ID isn't a secret, but keep real
  values out of public repositories.
- `callbackPort` must match the redirect URI on the app registration,
  `http://localhost:8080/callback` for port 8080.
- Never put a client secret in this file. If your app needs one, add the
  server with `claude mcp add ... --client-secret`, which keeps the secret
  in your system keychain.
- Claude Code asks you to approve servers from a project `.mcp.json`
  before it uses them. Sign in with `/mcp`.

<!-- REVIEW: test the sign-in in a sandbox. Not confirmed: whether the F&O MCP endpoint supports Claude Code's OAuth discovery, whether the app needs a "scopes" value in the oauth block (the Foundry guide uses https://<environment>/.default and the delegated mcp.tools permission on the Dynamics ERP API), and which Entra platform type the redirect URI needs. -->
