# CLAUDE.md: example for an F&O repository

<!-- Example only. Copy this file to the root of your F&O repository and
     change the names. Claude Code reads it at the start of every session
     in that repository. Keep it short: facts that are true for every task.
     Put step-by-step procedures in skills. -->

## What this repository is

Dynamics 365 Finance and Supply Chain Management customizations for Contoso.
X++ source is stored as metadata XML under `Metadata/<Package>/<Model>/`.
Custom models: `ContosoSales`, `ContosoIntegration`. Object prefix: `Contoso`.

## Rules for every task

- Don't change anything under `Metadata/` unless I explicitly ask for a
  code change.
- Never run `git commit`, `git push`, `git reset` or `git checkout` without
  asking me first.
- You can't compile, deploy or run X++ here. Say so when it matters.
- No F&O environment is connected unless I say an ERP MCP server is
  connected, and you can see its tools.
- The only ERP MCP server for this repository is the UAT sandbox
  (`d365-erp-uat`). Never add or use a production endpoint.
- Read first. Before any create, update, delete, form save, posting button
  or custom action through MCP, show me the environment, company, record
  keys and values, and wait for my yes. Every time.
- Never write customer data, account numbers, client IDs or secrets into
  files in this repository.
- Generated documentation goes under `docs/`.

## Conventions

- Extension classes: `<Target>_Contoso_Extension`, `final`.
- Labels in the `@Contoso` label file. No hard-coded user text.
- Branches: `feature/<work-item-id>-<short-name>`; pull requests into `main`.

## Skills

Use `erp-mcp-assistant` for anything that reads or changes F&O data
through the ERP MCP server.
