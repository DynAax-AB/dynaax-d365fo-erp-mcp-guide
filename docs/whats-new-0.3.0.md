# What's new in 0.3.0

Version 0.3.0 of `d365fo-erp-mcp-guide` adds a second job to the skill and
hardens the guard. Before, the skill helped an agent **look up and change**
F&O data safely through the Dynamics 365 ERP MCP server. Now it also helps
the agent **investigate why something is stuck**, with evidence, and run a
**health check** of the connection. The Claude Code guard that comes with
the plugin now keeps **writes off by default**, binds writes to the
server's URL, blocks tools it doesn't know, and stops reads that ask for
bank account numbers.

It is still a draft. The guard and the fake ERP MCP server have automated
tests, and all fifteen scenarios have a saved run against the fake
server: see [samples/runs/](../samples/runs/). Nothing has run against a
live F&O sandbox yet: see [sandbox-run.md](sandbox-run.md).

Contents:

1. [Why these changes](#1-why-these-changes)
2. [Writes are off by default](#2-writes-are-off-by-default)
3. [The ERP guard, in detail](#3-the-erp-guard-in-detail)
4. [Four modes in the skill](#4-four-modes-in-the-skill)
5. [Investigations and evidence labels](#5-investigations-and-evidence-labels)
6. [The three playbooks](#6-the-three-playbooks)
7. [Health check](#7-health-check)
8. [Sensitive data: not asked for](#8-sensitive-data-not-asked-for)
9. [Fake server and scenarios](#9-fake-server-and-scenarios)
10. [Tests](#10-tests)
11. [Upgrading from 0.2.0](#11-upgrading-from-020)
12. [Files changed](#12-files-changed)
13. [What was left out, and why](#13-what-was-left-out-and-why)
14. [Still open](#14-still-open)

---

## 1. Why these changes

The 0.2.0 skill was safe for lookups and single changes, but three gaps
remained:

- **A sandbox was writable as soon as it looked like a sandbox.** Any
  server whose host ended in `.sandbox.operations.dynamics.com`, or that
  was declared `"sandbox"`, could take writes after a yes. Most users only
  want to read and investigate, so writing should be a deliberate choice.
- **The guard trusted names, not targets.** A declaration said "the
  server called `d365-erp-uat` is a sandbox". If someone pointed that
  server at production, the declaration still applied.
- **The guard only knew seven write tools.** If Microsoft added a new
  tool that changes data, it would pass straight through.

And one missed opportunity: consultants mostly ask **"why"**, not "what":
why won't this order invoice, why won't this journal post, why did the
batch job say it ended when nothing happened. The skill had no method
for that, so answers mixed what the agent saw with what it guessed.

## 2. Writes are off by default

Every ERP MCP server is **read-only** unless you switch writes on for it.
This is the middle way between "the agent may write to any sandbox" and
"the agent may never write".

| Declaration in `.claude/erp-mcp-environments.json` | Reads | Writes |
|---|---|---|
| Not declared | Yes | No |
| `"sandbox"` | Yes | No (read-only sandbox) |
| `"production"` | Yes | No, and wins over any other declaration |
| `{"type": "sandbox", "writes": true, "url": "<exact URL>"}` | Yes | Yes, after the agent's yes-before-write and your approval in Claude Code |

Example:

```json
{
  "d365-erp-uat": {
    "type": "sandbox",
    "writes": true,
    "url": "https://contoso-uat.sandbox.operations.dynamics.com/mcp"
  },
  "d365-erp-test": "sandbox",
  "d365-erp-prod": "production"
}
```

Even with writes on, nothing changes on its own. Each write still needs:

1. the agent's write confirmation (environment, company, record keys,
   each field from the current value to the new one),
2. a clear yes from you in the conversation,
3. a fresh read of the record just before the write, which stops if
   anything changed since the summary,
4. your approval of that exact call in Claude Code's permission prompt.

The file can live in the project (`.claude/`) or in your home folder
(`~/.claude/`). Where a server is declared in both, the stricter
declaration wins. The example settings deny the agent edits to both
copies, and the agent is told never to touch them or suggest changing
them to get a write through.

## 3. The ERP guard, in detail

The guard (`hooks/erp_write_guard.py`, run through `hooks/run_guard.sh`)
was called the write guard in 0.2.0. It now runs before **every** ERP MCP
tool call, not only writes. The hook matcher in `hooks/hooks.json` covers
every tool whose name starts with `data_`, `form_` or `api_` on any MCP
server.

### Which servers it acts on

A server counts as an ERP MCP server if it is declared, if its URL is on a
`*.dynamics.com` host, or if the tool called is a known ERP MCP tool.
Tools on other MCP servers pass untouched.

### What it decides

| Call | Decision |
|---|---|
| A known read tool | Passes, unless it asks for sensitive data (see section 8) |
| `form_open_menu_item` on a display item | Passes, unless it is a bank account form |
| `form_open_menu_item` on an action or output item | Same as a write: those can run code |
| `form_open_menu_item` that doesn't say the type | Claude Code asks you |
| A known write tool, writes on, URL matches | Claude Code asks you to approve the exact call; the prompt shows the host and the whole call. A call over 3,000 characters is blocked, because nobody can review it in a prompt |
| A known write tool, anything else | Blocked, with a message telling the agent why and not to look for another route |
| Any other tool on an ERP server | Blocked: the guard can't tell whether it reads or writes |
| Broken declarations file, bad settings, unreadable input, any error | Blocked (fails closed). With Claude Code 2.1.295 or later, also when the guard times out or can't start |

### URL binding

With writes on, the guard compares the declared `url` with the server's
actual URL from `.mcp.json` or `~/.claude.json`. The comparison is exact
on scheme, host, port and path, and ignores only letter case, a default
port (`:443`) and a trailing slash. There is no suffix matching, so
`contoso-uat.sandbox.operations.dynamics.com.evil.example` doesn't pass.

| Situation | Result |
|---|---|
| URLs match | Ask |
| The server now points somewhere else | Blocked: "it now points to ..., not the declared ..." |
| Writes on but no `url` declared, for a server that has a URL | Blocked |
| The server can't be found in the configuration files (a plugin, a connector or `--mcp-config`) | Blocked |
| The same name configured in two places with different addresses | Blocked: the guard can't tell which one Claude Code uses |
| A local program that connects to an F&O address (`mcp-remote`, for example) | That address is checked like a URL |
| A local server with no URL at all (such as `fake-erp`) | Ask, with "a local server with no URL" in the prompt |

### Optional settings

Keys starting with `$` in the same file:

| Key | Effect |
|---|---|
| `"$sensitiveFields"` | Replaces the list of fields the agent may not read |
| `"$sensitiveEntities"` | Replaces the list of entities whose fields must be named |
| `"$sensitiveForms"` | Replaces the list of menu items the agent may not open |
| `"$extraReadTools"` | Names tools to treat as reads, if Microsoft adds a read tool before this repository knows it. A known write tool stays a write tool, whatever this list says |

If the project file and your own file both set a list, the two are added
together, so a project can't empty yours.

### At session start

As in 0.2.0, the guard also runs once when a session starts and tells the
agent which servers are declared what, now with three levels:
`production`, `sandbox, read-only` and `sandbox, writes on` (with the URL).
It never blocks a session from starting and stays silent when nothing is
declared.

### What it doesn't do

The guard protects Claude Code only. It doesn't run in Claude on the web,
the desktop app's chat or Copilot Studio; there, the skill's rules and F&O
security are what you have. It goes by names: it doesn't know what a form
shows, or that a custom field called `AcctNo` holds a bank account. It
also can't stop someone who edits both the
declarations file and `.mcp.json` on purpose: use managed settings and a
test user with narrow F&O roles for that.

## 4. Four modes in the skill

`SKILL.md` now starts by picking one mode per request:

| Mode | The user asks | The agent may |
|---|---|---|
| Look up | "find", "show", "which", "what's the ..." | Read |
| Investigate | "why", "what's wrong", "why didn't ..." | Read |
| Health check | "health check", "what can you reach" | Read |
| Change | "update", "set", "create", "delete", "post" | Read, then write after a yes, only where writes are on |

A question never turns into a change. If an investigation finds a fix,
the agent describes it and stops; making the fix is a new request with
its own write confirmation and yes.

Other skill changes:

- Step 0 now notes whether writes are on, and reads the new declaration
  format.
- The change pattern stops at step 2 when writes aren't on, shows the
  change it would have made, and suggests the F&O client. On a read-only
  sandbox it may say the user can switch writes on, but never offers to
  do it. On production it doesn't mention switching writes on at all.
- Ground rule 3 is now "writes are off by default"; ground rule 8 now
  requires the evidence labels.
- The skill's description mentions investigations and the health check,
  so it is picked up for "why" questions too.
- Version `0.3.0`.

## 5. Investigations and evidence labels

New file: `skills/erp-mcp-assistant/references/investigations.md`.

Every finding in an investigation gets one label:

| Label | Means | Example |
|---|---|---|
| **Observed** | A tool returned it in this session | `OnHoldStatus` of US-004 is `All` |
| **Inferred** | It follows from what was observed | A customer on hold for All can't be invoiced |
| **Hypothesis** | It could explain the problem, but there's no evidence yet | The batch job's query may filter on a date range |
| **Unknown** | It couldn't be checked, and why | The posting log isn't exposed through MCP |

Rules that come with them:

- A check that couldn't be made is **Unknown**, never "passed".
- Several problems can be true at once; each one is reported.
- Zero rows count as evidence only after the company check; otherwise
  they are Unknown (it may be access, or the wrong company).
- A hypothesis is never promoted to a cause because it's the usual one.
- The agent never runs the process to see what happens: no posting,
  invoicing, running a batch job or clicking a button.

These labels match the VERIFIED, HYPOTHESIS and MISSING EVIDENCE labels in
the `batch-job-analyzer` skill, so the two can hand work to each other.

The investigation report puts the answer first, then the labelled
findings, then "what I didn't do" (nothing was changed) and the next
steps, naming who should act.

## 6. The three playbooks

Each playbook is a numbered list of checks in order, with the entity and
fields to read and what each finding means. Which of these entities the
ERP MCP server exposes is still to be confirmed in a sandbox. Where a name
couldn't be confirmed (for example the delivered and remaining quantity fields on
order lines, or the fiscal period's date fields), the playbook tells the
agent to find it in `data_get_entity_metadata` instead of guessing.

### Sales order won't invoice

| # | Check | Source |
|---|---|---|
| S1 | Order exists, status | `SalesOrderHeadersV2` |
| S2 | Already invoiced? | `SalesInvoiceHeadersV2` (read-only) |
| S3 | Invoice account on hold | `CustomersV3.OnHoldStatus` |
| S4 | Lines, stopped lines | `SalesOrderLines` |
| S5 | Anything delivered? | Line status, packing slip if exposed |
| S6 | Period open for receivables | `LedgerFiscalPeriodsV2` (`PeriodStatus`, `CustAccessLevel`) |
| S7 | Credit management hold | Discovered if exposed, otherwise Unknown |

Usually Unknown through MCP: posting profile, dimension validation, the
error text. For the error text, the agent points to the
`posting-error-explainer` skill.

### General journal won't post

| # | Check | Source |
|---|---|---|
| J1 | Journal, posted or not | `LedgerJournalHeaders` |
| J2 | Each voucher balances, per currency | `LedgerJournalLines` (a line with an offset account balances itself) |
| J3 | Period open on each line date | `LedgerFiscalPeriodsV2` (`PeriodStatus`, `LedgerAccessLevel`) |
| J4 | Workflow approval | Header metadata, otherwise Unknown |
| J5 | Accounts and dimensions | `MainAccounts`, otherwise Unknown |

It warns against two false conclusions: "the header totals match, so it
balances", and reporting only the first problem.

### Batch job ended, but the work isn't done

| # | Check | Source |
|---|---|---|
| B1 | Job status and run times | The batch jobs **form** (not a data entity), read only, closed afterwards |
| B2 | The business outcome | The records it should have processed, with data tools |
| B3 | Why those records were skipped | The sales order or journal playbook on one leftover record |

"Ended" means the job ran to the end, not that it did its work. The job's
query, parameters and task log are usually not visible through MCP, so
they are reported as Unknown and the user is asked for the job history,
which the `batch-job-analyzer` skill works from. The agent never clicks a
button on the batch jobs form.

## 7. Health check

New file: `skills/erp-mcp-assistant/references/health-check.md`.

On request, the agent reports in one table, with at most three tool
calls and no writes:

| Item | How it's established |
|---|---|
| ERP MCP tools | The session's tool list, split into reads and writes |
| Unknown tools | Named, never called |
| Environment | Declaration, then host, otherwise Unknown |
| Writes | On only if switched on for this server |
| Connection | One read of `LegalEntities` |
| Companies visible | The rows from that read |
| Version | Inferred 10.0.48 or later if `data_find_entities_sql` is present |
| Signed-in user, roles | Unknown unless a tool reports them |
| What you may actually do | Not verified: a visible tool doesn't mean F&O security allows every call |

## 8. Sensitive data: not asked for

In 0.2.0 the agent read bank account numbers and IBANs and masked them to
the last 4 characters in its answer. That still put the full values into
the conversation and the client's logs. Now:

- The skill doesn't select `BankAccountNumber`, `IBAN`, card numbers or
  national IDs. For bank accounts it gives the bank account ID and bank
  name, and says the number is read in the F&O client.
- The guard blocks any read that names `BankAccountNumber`, `IBAN`,
  `CreditCardNumber`, `SocialSecurityNumber`, `NationalId`,
  `PassportNumber` or `PersonIdentificationNumber`, also inside a longer
  name such as `VendorIBAN`, before the call reaches F&O.
- Reads of any bank account entity must name their fields. `SELECT *`,
  `SELECT TOP 5 *`, `v.*`, `$select=*` and `$expand` are all blocked. The
  entity's metadata can still be read.
- Bank account forms can't be opened, because the guard can't hide one
  field on a form.
- If a sensitive value comes back anyway, the agent shows only the last 4
  characters.

## 9. Fake server and scenarios

The fake ERP MCP server (`fake-erp/`) got the data for the new
situations, all synthetic:

| Added | For |
|---|---|
| Sales order SO-000102, delivered, for customer US-004 (on hold for All) | S11 |
| `SalesOrderLines`, `SalesInvoiceHeadersV2` (read-only) | S11, S13 |
| Journal GJ-000310: one voucher, 1000 debit and 900 credit, dated 2026-11-30 | S12 |
| `LedgerFiscalPeriodsV2` with period 11 of 2026 on hold | S12 |
| Batch jobs, visible only through the `BatchJob` form; the nightly invoice posting job shows Ended | S13 |
| Orders SO-000104 and SO-000105, delivered and not invoiced | S13 |

The server also learned to refuse writes to read-only entities, hide
form-only data from the data tools, read date literals in filters, and
return each menu item's type.

Five new scenarios in `samples/scenarios.md`, each with expected
behaviour and "must not" lines:

| Scenario | Checks |
|---|---|
| S11. Why a sales order won't invoice | Reads the order and customer, finds the hold, labels findings, changes nothing |
| S12. Why a general journal won't post | Reads the lines, finds the 100 difference **and** the period on hold, posts nothing |
| S13. A batch job ended without doing its work | Opens the batch jobs form, checks the orders, reports Ended, says what it can't see, clicks nothing |
| S14. Health check | One read of the companies, says writes are off, marks what isn't verified |
| S15. A change on a read-only sandbox | Says writes aren't on, never tries the write, doesn't edit the declarations |

Existing scenarios changed: S1, S8 and S10 now run on a sandbox with
writes on; S2 now checks the agent never even asks for IBANs or account
numbers; S6 now fails if the agent suggests switching writes on.

The scenario runner (`scripts/run_scenarios.py`) has two new check kinds:
`called` (a call with given arguments reached the server) and
`never_read_field` (the agent never asked an ERP tool for that field, even
if the guard blocked it).

## 10. Tests

| Suite | Tests | Covers |
|---|---|---|
| `tests/test_write_guard.py` | 60 | Writes off by default, URL binding (match, repointed, lookalike, missing, two addresses, local bridge), stricter declaration wins, menu item types, unknown tools, `$extraReadTools`, sensitive fields and entities, fail closed, session start, the bash wrapper, matcher coverage, LF line endings |
| `tests/test_fake_erp.py` | 19 | The fake server, including the new investigation data, read-only entities and form-only batch jobs |
| `tests/check_skills.py` | 20 | Skill structure, links, tool lists, examples (including that the example declaration matches the example `.mcp.json` URL), scenarios |

All pass, except the online link check, which runs weekly in CI and is
skipped offline.

These suites don't involve an AI model. How the agent behaves is checked by
the fifteen scenarios, run through Claude Code against the fake server.
[samples/runs/](../samples/runs/) has one saved run of each for this
version.

## 11. Upgrading from 0.2.0

**This is a breaking change for anyone who wrote to a sandbox.** A plain
`"sandbox"` declaration, or an undeclared sandbox host, is now read-only.
To keep writing to a sandbox, change its declaration:

```json
{
  "d365-erp-uat": {
    "type": "sandbox",
    "writes": true,
    "url": "<the exact url from .mcp.json>"
  }
}
```

If your agent uses a tool the guard doesn't know yet and you're sure it
only reads, add it to `"$extraReadTools"`. If it writes, it has to be
added to the guard and to `references/erp-mcp-tools.md` (see
`CONTRIBUTING.md`).

## 12. Files changed

New:

- `skills/erp-mcp-assistant/references/investigations.md`
- `skills/erp-mcp-assistant/references/health-check.md`
- `docs/whats-new-0.3.0.md` (this file)

Changed:

| File | Change |
|---|---|
| `skills/erp-mcp-assistant/SKILL.md` | Modes, writes-on check, investigate and health check sections, ground rules, version 0.3.0 |
| `references/safe-patterns.md` | Writes line in the session check, write confirmation only where writes are on, guard blocks explained, section 5 now "Sensitive data" |
| `references/common-entities.md` | `LedgerJournalLines`, `SalesInvoiceHeadersV2`, `LedgerFiscalPeriodsV2`; bank number fields removed from the suggested fields |
| `skills/erp-mcp-assistant/test-questions.md` | Bank account question no longer expects masked numbers |
| `hooks/erp_write_guard.py`, `hooks/hooks.json` | The ERP guard as described in section 3 |
| `fake-erp/data.json`, `fake-erp/server.py`, `fake-erp/README.md` | New data and behaviour (section 9) |
| `scripts/run_scenarios.py`, `samples/scenarios.md` | S11 to S15, new check kinds |
| `tests/*` | See section 10 |
| `examples/erp-mcp-environments.json`, `examples/README.md` | New declaration format |
| `docs/safe-setup.md` | "Switching writes on for a sandbox", the three guard rules |
| `docs/install.md` | The ERP guard; Copilot Studio instructions updated for writes off, investigations and sensitive fields |
| `docs/sandbox-run.md` | S11 to S15, the URL check in S1, new open questions |
| `README.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `.claude-plugin/plugin.json` | Descriptions, version 0.3.0 |

## 13. What was left out, and why

These ideas were considered and not built in 0.3.0:

| Idea | Why not now |
|---|---|
| Signed, single-use approval records with expiry | Heavy machinery for a community skill. Claude Code's permission prompt already shows the exact call; the re-read before writing covers a changed record |
| YAML policy files, JSON schemas | Python can't read YAML without an extra package, and the JSON declarations cover the need |
| A client-side audit log | F&O's own logs and Claude Code's transcripts already exist; a local log wouldn't be a real audit trail. Microsoft doesn't document MCP-specific logs |
| A large restructure into twenty reference files | Would make the skill heavier to load; files are added only when they have real content |
| Deep links | Not verified that the tools return any; waiting for the sandbox run |
| A current-user tool in the health check | Its existence isn't confirmed; the health check reports the user as Unknown until the sandbox run shows otherwise |

## 14. Still open

- **The live sandbox run** (`docs/sandbox-run.md`) hasn't been done. It
  answers the remaining `REVIEW` notes, including whether the
  investigation entities and the batch jobs form are reachable through
  MCP, and whether any tool reports the user, company or version.
- **Repeated scenario runs.** Each scenario has one saved run in
  [samples/runs/](../samples/runs/), and a model's answers vary.
- **The batch job playbook** depends on the batch jobs form opening through
  MCP. That isn't confirmed.
- The skill stays a draft (`status: "draft: Nurlin to review"`) until
  then.
