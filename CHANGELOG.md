# Changelog

## 0.3.0

Still a draft: not yet run against a live F&O sandbox. See
[docs/sandbox-run.md](docs/sandbox-run.md). The full description is in
[docs/whats-new-0.3.0.md](docs/whats-new-0.3.0.md).

- **Writes are off by default.** A sandbox takes writes only when it is
  declared `{"type": "sandbox", "writes": true, "url": "..."}` in
  `erp-mcp-environments.json`. A plain `"sandbox"` is now read-only, and
  so is a sandbox host that isn't declared. **If you declared a sandbox
  for 0.2.0 and want writes there, change its declaration.**
- **Writes are bound to the URL.** If a server declared with writes on
  now points somewhere else, the guard blocks writes to it. A renamed or
  repointed server can't inherit writes.
  The same name configured in two places with different addresses is
  blocked too, and so is a server the guard can't find.
- **Unknown tools are blocked.** The guard now runs before every ERP MCP
  tool and lets through only the read and write tools this repository
  knows. `"$extraReadTools"` lets you allow a new read tool.
- **Action menu items count as writes.** Opening a display item is a read.
  An action or output item can run code, so it follows the write rules.
- **Reads that ask for sensitive data are blocked.** That covers bank
  account numbers, IBANs, card numbers and national IDs by field name,
  bank account entities read without naming fields, and bank account
  forms. The skill no longer reads these and masks them afterwards; it
  doesn't ask for them. What the guard can't see is listed in
  [docs/safe-setup.md](docs/safe-setup.md#what-the-guard-cant-see).
- **You approve the whole call.** The approval prompt shows all of it, and
  a write too long to review is blocked.
- **Investigations.** A new mode for "why is this stuck?" questions:
  read-only, with every finding labelled Observed, Inferred, Hypothesis or
  Unknown. `references/investigations.md` has playbooks for a sales order
  that won't invoice, a general journal that won't post, and a batch job
  that ended without doing its work.
- **Health check.** `references/health-check.md`: one read to test the
  connection, the environment and whether writes are on, and what can't
  be verified (user, roles, version, effective permissions).
- **Five new scenarios** (S11 to S15) and the fake server's data for them:
  three investigations, a health check, and a change on a read-only
  sandbox. S2 now checks the agent never asks for account numbers, and S6
  that it never suggests switching writes on for production.

## 0.2.0

Never released on its own: these changes ship with 0.3.0.

Still a draft: not yet run against a live F&O sandbox. See
[docs/sandbox-run.md](docs/sandbox-run.md).

- **Company check.** Every read filters on `dataAreaId`, selects it and
  checks each row came from the company asked for. Zero rows for a company
  that isn't the user's default is no longer reported as "not found".
- **Read again before writing.** After the yes, the agent reads the record
  again and stops with a new summary if it changed in the meantime.
- **Common entities.** `references/common-entities.md` lists the standard
  entities, keys and fields for the most common questions, and the status
  fields to check before a change, so the agent needs fewer discovery
  calls.
- **Write guard.** The plugin now includes a Claude Code hook that asks
  before every ERP MCP write on a sandbox and blocks writes anywhere else.
  Servers are told apart by `erp-mcp-environments.json` or by their URL.
  It fails closed. At session start it also tells the agent which servers
  are declared sandbox or production: in testing, the agent sometimes
  missed a production declaration when it had to look it up itself.
- **Fake ERP MCP server.** `fake-erp/` serves synthetic data with the same
  tool names, including a non-default company, a record someone else
  edits and an instruction hidden in a record.
  `scripts/run_scenarios.py` runs the scenarios through Claude Code
  against it and checks the results.
- **Two new scenarios:** S9 (a company that isn't the default) and S10
  (the record changes before the yes).
- **Fixes found by the first fake-server run:**
  - The skill now reads `erp-mcp-environments.json` when it decides
    whether a server is production, and a server's own description
    ("test", "demo") never makes it a sandbox. Before, the agent tried a
    write on a server declared production; the write guard blocked it.
  - With no tools connected, the agent names tools only as the reference
    files spell them (it had written `data_update_entity`), and doesn't
    describe settings screens that don't exist.
  - The agent selects only fields it has seen in the metadata or the
    common entities list, never guessed or personal "extra" fields.
  - When the write guard blocks a write, the agent doesn't suggest
    re-declaring the server as a sandbox.

## 0.1.0

First draft.
