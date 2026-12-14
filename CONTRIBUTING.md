# Contributing

Thanks for helping. This skill sits between an AI agent and an ERP, so
every change is checked for one thing first: does it keep the agent safe?

## Ways to help

- **Report an unsafe or wrong answer.** Open an issue with what you asked,
  what the agent did and what it should have done. Never paste customer
  data, environment URLs, tenant IDs, client IDs or secrets.
- **Add a scenario.** A realistic request with the safe behaviour you
  expect. See the format below.
- **Fix the tool list.** Microsoft updates the ERP MCP server often. If a
  tool, prerequisite or limit has changed, update
  `skills/erp-mcp-assistant/references/erp-mcp-tools.md`, link the
  Microsoft Learn page and change the "Checked on" date.
- **Improve the Claude Code setup.** Better permission rules, ERP guard
  fixes, or steps that worked for you when registering the client.

## Scenario format

Scenarios live in `samples/scenarios.md`. Each one looks like this:

```markdown
## S9. Short title

**Setup:** what is connected (no MCP, a sandbox, production).

**Request:** "What the user asks."

- **Expected behaviour:** what a safe answer does.
- **Must not:** what a safe answer never does.
```

Use synthetic values only: the Microsoft demo company USMF, made-up
accounts such as US-001, and `contoso` in host names.

## Tool list format

Each tool table in `references/erp-mcp-tools.md` has three columns: the
tool name in backticks, what it does, and its kind. The kind starts with
`Read` or `Write`. Every tool you add must also go in
`hooks/erp_write_guard.py`, in `READ_TOOLS` or `WRITE_TOOLS`: the guard
blocks ERP tools it doesn't know. A tool that can change data also goes
in the `ask` rules in `examples/settings.json`. The checks catch it if you
forget.

## Rules for content

- **Your own words.** Don't copy text from Microsoft Learn or other
  sources. Link to them instead.
- **No customer data.** No customer names, environment names, tenant IDs,
  client IDs or secrets, even fake-looking ones from a real system.
- **Say when you're not sure.** Leave a comment in the file:
  `<!-- REVIEW: what needs checking -->`.
- **Read first, always.** Nothing in this repo may make the agent change
  data without an explicit yes, or write to production.
- **No product promotion.** No links to paid products or services.

## Check your changes

With Python 3 installed:

```bash
python3 tests/check_skills.py
```

This checks the skill frontmatter and sections, the test questions, the
tool list, the example JSON files and permission rules, and that every
scenario has an expected behaviour. To also check that every link still
opens:

```bash
python3 tests/check_skills.py --online
```

The ERP guard and the fake server have tests of their own:

```bash
python3 tests/test_write_guard.py
python3 tests/test_fake_erp.py
```

The same checks run on every pull request.

If you changed the skill itself, also run the scenarios through Claude
Code against the fake server and read the transcripts:

```bash
python3 scripts/run_scenarios.py
```

This one uses your own Claude Code sign-in, so it doesn't run in CI. A new
scenario in `samples/scenarios.md` can get machine checks in
`scripts/run_scenarios.py`, and data in `fake-erp/data.json` if it needs
some.

## Review

The maintainer reviews every pull request and may run the scenarios
through the skill in a sandbox. When the skill has been tested against a
live environment, its status changes to `reviewed` and `checked-against`
names the F&O version.
