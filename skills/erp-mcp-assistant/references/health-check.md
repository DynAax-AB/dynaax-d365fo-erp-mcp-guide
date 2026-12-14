# Health check

Run this when the user asks for an ERP MCP health check, or asks what you
can reach. It only reads, takes at most three tool calls, and never writes
to test a connection.

## What to check

| Item | How | If you can't tell |
|---|---|---|
| ERP MCP tools | The tool names in this session, grouped as reads and writes by `erp-mcp-tools.md` | "No ERP MCP tools connected", and stop there (section 6 of `safe-patterns.md`) |
| Unknown tools | Any ERP tool that isn't in `erp-mcp-tools.md` | Name it. Don't call it: it may write |
| Environment | The declarations file in Claude Code, then the endpoint's host | Unknown: treat as production |
| Writes | On only for a sandbox the user switched writes on for | Off |
| Connection | One read: `data_find_entities` on `LegalEntities`, fields `LegalEntityId` and `Name` | Quote the error and use the failure table (section 7 of `safe-patterns.md`) |
| Companies | The rows from that read | Unknown |
| Version | `data_find_entities_sql` in the tool list suggests 10.0.48 or later | Unknown |
| Signed-in user, roles, default company | Only if a tool in this session reports them | Unknown. Never guess from a name |
| What you may actually do | Not testable by reading | Not verified: seeing a tool doesn't mean F&O security lets it through for every record |

## Report

```text
**ERP MCP health check**

| Item | Status | Evidence |
|---|---|---|
| ERP MCP tools | Verified: <n> reads, <n> writes | <tool names> |
| Unknown tools | <none | names> | Not called |
| Environment | <sandbox | production | unknown> | <declared in ... | host ... | can't see> |
| Writes | <on | off> | <why> |
| Connection | <Verified | Error> | LegalEntities read, <n> rows |
| Companies visible | <list | Unknown> | Same read |
| Version | <Inferred: 10.0.48 or later | Unknown> | <why> |
| Signed-in user and roles | Unknown | No tool reports them |
| What you may do | Not verified | Tools are visible; permissions are checked per call |

**In short:** <one or two sentences: ready for lookups and investigations,
writes on or off, and the one thing to fix if something is wrong.>
```

Status words: **Verified** (a tool showed it), **Inferred** (follows from
what you saw), **Unknown**, **Not verified** (can't be tested by reading),
**Error**.

Don't list every tool in every answer. The health check is the one place
for that.

<!-- REVIEW: check in a sandbox whether any ERP MCP tool reports the signed-in user, default company or application version, and add it here. -->
