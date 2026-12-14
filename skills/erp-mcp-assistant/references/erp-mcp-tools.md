# Dynamics 365 ERP MCP server: what Microsoft documents

Checked on 2026-12-02 against these Microsoft Learn pages (each dated
August 2026, last updated 1 September 2026):

- [Use Model Context Protocol for finance and operations apps](https://learn.microsoft.com/en-us/dynamics365/fin-ops-core/dev-itpro/copilot/copilot-mcp)
- [Security for Dynamics 365 ERP MCP](https://learn.microsoft.com/en-us/dynamics365/fin-ops-core/dev-itpro/copilot/mcp/mcp-security)
- [Files and attachments with Dynamics 365 ERP MCP](https://learn.microsoft.com/en-us/dynamics365/fin-ops-core/dev-itpro/copilot/mcp/mcp-attachments)
- [Connect with VS Code](https://learn.microsoft.com/en-us/dynamics365/fin-ops-core/dev-itpro/copilot/mcp/mcp-vscode)
  and [Connect with Microsoft Foundry](https://learn.microsoft.com/en-us/dynamics365/fin-ops-core/dev-itpro/copilot/mcp/mcp-foundry)

Microsoft changes this server often. Treat this file as a map that may be
out of date. The tool list in your own session always wins over this file.

## Prerequisites

- F&O version 10.0.47 or later, or 10.0.46 with PQU-2, or 10.0.45 with
  PQU-7.
- The feature **Dynamics 365 ERP Model Context Protocol server** in Feature
  management. Microsoft says it is on by default.
- The agent platform is listed, with Allowed set to true, on
  **System administration > Setup > Allowed MCP clients**.
- A Tier 2 or higher environment, or a Unified Developer Environment (UDE).
  Cloud-hosted environments (CHE) are not supported.
- The endpoint is the environment's base URL followed by `/mcp`, for
  example `https://contoso.operations.dynamics.com/mcp`.

An older "static" ERP MCP server with 13 fixed tools, built on the
Dataverse connector, is retired from 1 October 2026. This file covers the
dynamic server only.

## Data tools (OData data entities)

Microsoft recommends data tools over form tools for plain create, read,
update and delete work: fewer calls and better performance.

| Tool | What it does | Kind |
|---|---|---|
| `data_find_entity_type` | Searches for data entity types and returns several candidates | Read |
| `data_get_entity_metadata` | Returns an entity's metadata; needed before the find, create, update and delete tools | Read |
| `data_find_entities` | Reads records with OData | Read |
| `data_find_entities_sql` | Reads records with a SQL-style query; replaces `data_find_entities` from version 10.0.48 | Read |
| `data_create_entities` | Creates records (no deep inserts) | Write |
| `data_update_entities` | Updates records | Write |
| `data_delete_entities` | Deletes records | Write |

From 10.0.48 the two find tools take an optional `returnAsResource` flag.
It returns the result as a file instead of inline text, which raises the
limit from about 160 KB to 5 MB. That output feature is in preview and
needs the feature **Enable output menu items for MCP**.

## Form tools (work through pages the way a user would)

Form tools run form logic on the server, so they are slower and can
trigger the same business logic a user would.

| Tool | What it does | Kind |
|---|---|---|
| `form_find_menu_item` | Finds menu items the user's roles can open | Read |
| `form_open_menu_item` | Opens a menu item. A display item opens a form; an action or output item can run code | Read for a display item. Treat an action or output item as a write |
| `form_find_controls` | Finds controls on the open form, one search term per call | Read |
| `form_filter_form` | Filters the form | Read |
| `form_filter_grid` | Filters a grid ("matches" only) | Read |
| `form_sort_grid_column` | Sorts a grid by a column | Read |
| `form_select_grid_row` | Selects a grid row | Read |
| `form_open_or_close_tab` | Opens or closes a tab (tabs start closed) | Read |
| `form_open_lookup` | Opens a lookup on a control | Read |
| `form_close_form` | Closes the form | Read |
| `form_set_control_values` | Sets values on controls (not for lookups) | Write |
| `form_click_control` | Clicks a control or button; a button can post, delete or run a process | Write |
| `form_save_form` | Saves the form | Write |

Microsoft says the find tool returns display and action menu items. It
doesn't say what opening an action item does. In F&O, an action menu item
runs a class, so this skill treats opening one as a change.
<!-- REVIEW: check in a sandbox whether form_open_menu_item takes the menu item's type, what that parameter is called, and whether opening an action item runs its class. -->

A form tool response holds at most 25 grid rows of form state. If you see
25 rows, say the list may be cut off.

## Action tools (custom business logic)

| Tool | What it does | Kind |
|---|---|---|
| `api_find_actions` | Lists actions the user can call | Read |
| `api_invoke_action` | Runs an action | Write (treat every action as a change unless the user's team says it only reads) |

Actions are X++ classes built with the AI tool framework that implement
`ICustomAPI` and are secured through a menu action item. They show up on
the **Synchronize Dataverse Custom APIs** page.

## Documented limitations

- US English (en-us) metadata and guidance only. Dates, times and numbers
  use ISO format, whatever the user's locale.
- Some controls can't be used: calendar, organization chart, list view,
  availability view, HTML editor, image, radio button and time edit.
  Custom controls aren't supported.
- Menu items are limited to items in the navigation pane that the user's
  roles can open.
- Form tabs start closed; the agent has to open them.
- The document viewer, DocuUpload and FileUpload controls aren't
  supported. Attaching files to records works only through a Copilot
  Studio flow.
- Some administration forms are excluded, including security
  configuration, user role assignment, separation of duties, temporary
  roles, privileged access, users, user groups, Microsoft Entra ID
  applications and Feature management.
- Grids support only the "matches" filter: no "before", "after" or
  "between" on dates.
- Calls fail while the environment is down, for example during servicing.
- Adding the server to Copilot for finance and operations apps (the
  sidecar chat) isn't supported yet.

## Security model

- Every request runs as an authenticated user. There is no anonymous or
  shared path. For chat agents that is the user in the chat; an autonomous
  agent has its own identity.
- F&O security decides: roles, duties, privileges, record-level security
  and data security policies apply to every call. The server never grants
  more than the user has in the F&O client.
- Calls go through the normal application APIs, not the database. Business
  logic, validations and workflows run as usual.
- The server passes data through and doesn't store it. What the agent
  client keeps, and where it sends data, is up to the client and the
  customer.

Allowed by default on the Allowed MCP clients page:

- Microsoft Copilot Studio
- Visual Studio Code
- Microsoft Cowork
- Finance Agent
- Finance Agent (Sydney)

Any other client needs an app registration in Microsoft Entra ID, with its
client ID added on the Allowed MCP clients page and Allowed set to true.
The Foundry guide also gives the app the delegated permission `mcp.tools`
on the **Dynamics ERP** API.

## Cost

For clients other than Copilot Studio, Microsoft charges 0.1 Copilot
Credits per tool call (one credit per 10 calls), on top of the client's own
model costs. Users with Finance Premium or Supply Chain Management Premium
licenses are exempt from that charge. In Copilot Studio, tool calls bill as
agent actions instead.

## Not documented by Microsoft (as checked on the date above)

- A guide for Claude Code, or any client outside the default list. A
  Claude Code connection is your own configuration that your
  administrators must register, approve and test.
  <!-- REVIEW: check whether Microsoft has published a Claude Code or generic MCP client guide since this date. -->
- Logs or audit records that are specific to MCP calls. Changes made
  through the server run as the signed-in user, so the usual F&O change
  tracking for that user applies.
  <!-- REVIEW: confirm with Microsoft or in a sandbox how MCP calls show up in F&O logs, if at all. -->
- Which entities and forms your environment exposes. That depends on your
  version, extensions and the user's roles. Discover; don't assume.
