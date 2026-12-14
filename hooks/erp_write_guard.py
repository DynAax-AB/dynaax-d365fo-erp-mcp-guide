"""ERP guard: Claude Code hooks for the Dynamics 365 ERP MCP server.

As a PreToolUse hook it runs before every MCP tool call whose name starts
with data_, form_ or api_, and acts only on ERP MCP servers (declared
ones, servers on a *.dynamics.com host, or any server calling a known ERP
MCP tool):

- Known read tools pass, unless they ask for sensitive fields (bank
  account numbers, IBANs and similar), read a sensitive entity without
  naming fields, or open a sensitive form. Those are blocked before any
  data is returned.
- Opening a display menu item is a read. An action or output menu item can
  run code, so it follows the write rules. If the call doesn't say which
  kind it is, the user is asked.
- Write tools are blocked unless the server is declared a sandbox with
  writes on, bound to its URL. Then Claude Code asks the user to approve
  that exact call, every time. A call too long to show whole is blocked.
- Any other data_, form_ or api_ tool on an ERP server is blocked: the
  guard can't tell whether it reads or writes.

Declarations live in .claude/erp-mcp-environments.json (project) and
~/.claude/erp-mcp-environments.json (user):

    {
      "d365-erp-uat": {"type": "sandbox", "writes": true,
                       "url": "https://contoso-uat.sandbox.operations.dynamics.com/mcp"},
      "d365-erp-test": "sandbox",
      "d365-erp-prod": "production"
    }

"sandbox" alone means a read-only sandbox. Where a server is declared
twice, the stricter declaration wins. Keys starting with "$" are
settings: "$sensitiveFields", "$sensitiveEntities" and "$sensitiveForms"
replace the default lists (set in both files, the two lists are added
together), "$extraReadTools" names further tools to treat as reads. A
known write tool stays a write tool whatever that list says.

The guard sees names, not data. It finds server addresses in .mcp.json,
~/.claude.json and the managed-mcp.json file. It can't see a server from a
plugin, a claude.ai connector or --mcp-config, so writes there are blocked.
It can't tell what a form will show either, only which form is opened.

With --session-start it runs as a SessionStart hook instead and tells the
agent which servers are declared what. That mode never blocks and stays
silent when nothing is declared.

Fails closed: any error blocks the call. Exit code 2 blocks (the reason
goes to Claude on stderr); exit code 0 with JSON asks the user.

Needs only Python 3.8 or later. Tested by tests/test_write_guard.py.
"""

import json
import os
import re
import sys
import unicodedata
from pathlib import Path
from urllib.parse import urlparse

READ_TOOLS = {
    "data_find_entity_type", "data_get_entity_metadata", "data_find_entities",
    "data_find_entities_sql", "form_find_menu_item", "form_open_menu_item",
    "form_find_controls", "form_filter_form", "form_filter_grid", "form_sort_grid_column",
    "form_select_grid_row", "form_open_or_close_tab", "form_open_lookup", "form_close_form",
    "api_find_actions",
}
WRITE_TOOLS = {
    "data_create_entities", "data_update_entities", "data_delete_entities",
    "form_set_control_values", "form_click_control", "form_save_form", "api_invoke_action",
}
ROW_READ_TOOLS = {"data_find_entities", "data_find_entities_sql"}
MENU_ITEM_TOOL = "form_open_menu_item"
# Matched anywhere inside a name, in any case: "IBAN" also covers IBANCode.
DEFAULT_SENSITIVE_FIELDS = ["BankAccountNumber", "IBAN", "CreditCardNumber", "SocialSecurityNumber",
                            "NationalId", "PassportNumber", "PersonIdentificationNumber"]
DEFAULT_SENSITIVE_ENTITIES = ["BankAccount"]
DEFAULT_SENSITIVE_FORMS = ["BankAccount"]

# Greedy, because a server name can hold "__" itself: "D365 (PROD)" becomes D365__PROD_.
TOOL_NAME = re.compile(r"^mcp__(.+)__((?:data|form|api)_[A-Za-z0-9_]+)$")
SANDBOX_HOST = ".sandbox.operations.dynamics.com"
ERP_HOST = ".dynamics.com"
DECLARATIONS = "erp-mcp-environments.json"
MANAGED_FILES = ["/Library/Application Support/ClaudeCode/managed-mcp.json",
                 "/etc/claude-code/managed-mcp.json",
                 "C:/Program Files/ClaudeCode/managed-mcp.json"]
MAX_SHOWN = 3000  # a longer write can't be reviewed in an approval prompt
LOCAL = ""  # the address of a server that runs on this machine and names no URL

PRODUCTION, READ_ONLY_SANDBOX, WRITABLE_SANDBOX = 0, 1, 2
LEVEL_NAMES = {PRODUCTION: "production", READ_ONLY_SANDBOX: "sandbox, read-only",
               WRITABLE_SANDBOX: "sandbox, writes on"}


class Blocked(Exception):
    pass


def normalize(name):
    """Claude Code turns a server name into a tool-name prefix this way."""
    return re.sub(r"[^a-zA-Z0-9_-]", "_", name)


def inside(project, folder):
    """True if project is folder or lies in it."""
    def clean(p):
        return str(p).replace("\\", "/").rstrip("/").lower() + "/"
    return clean(project).startswith(clean(folder))


def canonical_url(url):
    """Exact comparison form: scheme, host, port and path. No suffix matching."""
    parts = urlparse(str(url).strip())
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    port = parts.port
    if port is None or (scheme, port) in (("https", 443), ("http", 80)):
        port_text = ""
    else:
        port_text = f":{port}"
    return f"{scheme}://{host}{port_text}{parts.path.rstrip('/')}"


def read_json(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as err:
        raise Blocked(f"can't read {path}: {err}")


def user_dirs():
    home = Path.home()
    config = os.environ.get("CLAUDE_CONFIG_DIR")
    return home, Path(config) if config else home / ".claude"


def project_dir(event):
    return os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()


def declaration_files(project):
    """Returns [(path, data)] for each declarations file that exists."""
    _, config_dir = user_dirs()
    found = []
    for path in (Path(project) / ".claude" / DECLARATIONS, config_dir / DECLARATIONS):
        data = read_json(path)
        if data is None:
            continue
        if not isinstance(data, dict):
            raise Blocked(f"{path} must be a JSON object of server names to declarations")
        found.append((str(path), data))
    return found


def parse_declaration(value, where):
    """Returns (level, url or None) for one declaration value."""
    if isinstance(value, str):
        kind, writes, url = value.strip().lower(), False, None
    elif isinstance(value, dict):
        kind = str(value.get("type", "")).strip().lower()
        writes = value.get("writes") is True
        url = value.get("url")
        if url is not None and not isinstance(url, str):
            raise Blocked(f"{where}: url must be text")
    else:
        raise Blocked(f"{where}: a declaration is 'sandbox', 'production' or an object with a type")
    if kind == "production":
        return PRODUCTION, url
    if kind == "sandbox":
        return (WRITABLE_SANDBOX if writes else READ_ONLY_SANDBOX), url
    raise Blocked(f"{where}: type {kind!r} isn't understood; use 'sandbox' or 'production'")


def settings(files):
    """Returns the "$..." lists: fields, entities, forms, extra read tools."""
    lists = []
    for name, default in (("$sensitiveFields", DEFAULT_SENSITIVE_FIELDS),
                          ("$sensitiveEntities", DEFAULT_SENSITIVE_ENTITIES),
                          ("$sensitiveForms", DEFAULT_SENSITIVE_FORMS),
                          ("$extraReadTools", [])):
        given = [data[name] for _, data in files if name in data]
        for value in given:
            if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
                raise Blocked(f"{name} must be a list of names")
        lists.append([v for value in given for v in value] if given else default)
    return lists


def declared(server, files):
    """Returns (level, [declared urls], [sources]) or None if not declared."""
    levels, urls, sources = [], [], []
    for path, data in files:
        for name, value in data.items():
            if name.startswith("$") or normalize(name) != server:
                continue
            level, url = parse_declaration(value, f"{path}, {name}")
            levels.append(level)
            sources.append(path)
            if url:
                urls.append(url)
    if not levels:
        return None
    return min(levels), urls, sources


def expand(text):
    """Fills in ${NAME} and ${NAME:-default}, the way Claude Code does."""
    return re.sub(r"\$\{(\w+)(?::-([^}]*))?\}",
                  lambda m: os.environ.get(m[1]) or (m[2] if m[2] is not None else m[0]), text)


def addresses_in(config):
    """Returns the addresses one server entry connects to.

    A local program can be a bridge to a remote server (mcp-remote, for
    example), so the F&O addresses in its arguments and environment count.
    """
    if config.get("url"):
        return {canonical_url(expand(str(config["url"])))}
    args = [expand(str(a)) for a in [config.get("command", "")] + list(config.get("args") or [])]
    env = [expand(str(v)) for v in (config.get("env") or {}).values()]
    found = [u for text in args + env
             for u in re.findall(r"(?:https?://)?[\w.-]+\.dynamics\.com\b[^\s\"',;]*", text, re.I)]
    found = found or [u for text in args for u in re.findall(r"https?://[^\s\"',;]+", text, re.I)]
    return {canonical_url(u if "://" in u else f"https://{u}") for u in found} or {LOCAL}


def server_addresses(server, project):
    """Returns every address configured under this server name.

    Claude Code uses one entry when a name is configured in several places.
    Which one depends on scopes and approvals the guard can't see, so it
    collects them all and check_write refuses when they differ.
    """
    home, config_dir = user_dirs()
    maps = []

    def add(data):
        if isinstance(data, dict) and isinstance(data.get("mcpServers"), dict):
            maps.append(data["mcpServers"])

    for folder in [Path(project)] + list(Path(project).parents):
        add(read_json(folder / ".mcp.json"))
    for path in MANAGED_FILES:
        add(read_json(path))
    for path in {home / ".claude.json", config_dir / ".claude.json"}:
        data = read_json(path)
        if not isinstance(data, dict):
            continue
        add(data)
        for key, project_settings in (data.get("projects") or {}).items():
            if inside(project, key):
                add(project_settings)
    return {address for servers in maps for name, config in servers.items()
            if normalize(name) == server and isinstance(config, dict)
            for address in addresses_in(config)}


def host_of(url):
    return (urlparse(url).hostname or "").lower() if url else ""


def shown(tool_input):
    """The call as text, with invisible and direction-changing characters spelled out."""
    text = json.dumps(tool_input, ensure_ascii=False, sort_keys=True)
    return "".join(f"\\u{ord(c):04x}" if unicodedata.category(c)[0] == "C" else c for c in text)


# Reading a call's input

def texts(value):
    """Every key and text in the input, with 'quoted values' taken out of query text."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from texts(item)
    elif isinstance(value, list):
        for item in value:
            yield from texts(item)
    elif isinstance(value, str):
        yield re.sub(r"'[^']*'", "''", value) if value.count("'") % 2 == 0 else value


def holds(text, names):
    """The first of these names found anywhere in the text, in any case."""
    return next((n for n in names if n.strip().lower() in text.lower()), None)


def values_of(value, word):
    """The values of every key whose name holds the word."""
    if isinstance(value, dict):
        for key, item in value.items():
            if word in str(key).lower():
                yield item
            else:
                yield from values_of(item, word)
    elif isinstance(value, list):
        for item in value:
            yield from values_of(item, word)


def names_its_fields(tool_input):
    """True if a row read lists the fields it wants, in a parameter, a URL or SQL."""
    everything = list(texts(tool_input))
    if any("*" in re.sub(r"(?i)\bcount\s*\(\s*\*\s*\)", "", text) for text in everything):
        return False
    if any(re.search(r"(?is)\bselect\b.+\bfrom\b", text) or re.search(r"(?i)\$select=\s*\w", text)
           for text in everything):
        return True
    return any(any(re.search(r"\w", text) for text in texts(value))
               for word in ("select", "fields", "columns") for value in values_of(tool_input, word))


def expands(tool_input, entities):
    """The sensitive entity this read pulls in through $expand, if any."""
    parts = [text for value in values_of(tool_input, "expand") for text in texts(value)]
    parts += [m for text in texts(tool_input) for m in re.findall(r"(?i)\$expand=([^&]+)", text)]
    return next((found for found in (holds(part, entities) for part in parts) if found), None)


def menu_item_kind(tool_input):
    """Returns "display", "runs code" or "unknown" from the call's type parameter."""
    kinds = " ".join(str(v).lower() for v in values_of(tool_input, "type"))
    if "action" in kinds or "output" in kinds:
        return "runs code"
    return "display" if "display" in kinds else "unknown"


# Decisions. Each returns (exit code, stdout, stderr).

def allow():
    return 0, "", ""


def block(reason):
    return 2, "", reason


def ask(reason):
    output = {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                     "permissionDecision": "ask",
                                     "permissionDecisionReason": reason}}
    return 0, json.dumps(output), ""


def check_read(tool, tool_input, fields, entities, forms):
    everything = list(texts(tool_input))
    for text in everything:
        field = holds(text, fields)
        if field:
            return block(
                f"ERP guard blocked {tool}: it asks for {field}, which is sensitive (bank or "
                f"personal data). Run the query again without that field. If the user needs the "
                f"full value, they read it in the F&O client, where their access is controlled.")
    if tool in ROW_READ_TOOLS:
        expanded = expands(tool_input, entities)
        if expanded:
            return block(
                f"ERP guard blocked {tool}: it expands {expanded} records, which hold sensitive "
                f"data. Read them in a query of their own and name the fields you need.")
        entity = next((e for e in (holds(text, entities) for text in everything) if e), None)
        if entity and not names_its_fields(tool_input):
            return block(
                f"ERP guard blocked {tool}: {entity} records hold sensitive data, so name the "
                f"fields you need instead of reading every field. Leave out "
                f"{', '.join(fields) or 'sensitive fields'}.")
    if tool == MENU_ITEM_TOOL:
        form = next((f for f in (holds(text, forms) for text in everything) if f), None)
        if form:
            return block(
                f"ERP guard blocked {tool}: a {form} form shows sensitive data and the guard "
                f"can't hide single fields on a form. Don't try another route. Point the user to "
                f"the form in the F&O client, where their access is controlled.")
    return allow()


def check_write(server, tool, tool_input, files, project):
    decl = declared(server, files)
    addresses = server_addresses(server, project)
    stop = (f"Tell the user what you would have changed, so they can make it in the F&O client. "
            f"Don't try another tool or route, don't suggest switching writes on or declaring "
            f"another server, and never edit .claude/{DECLARATIONS}.")
    how = (f"Writes are off unless the user declares the server in .claude/{DECLARATIONS} as "
           f'{{"type": "sandbox", "writes": true, "url": "<its exact URL>"}}. Only the user may '
           f"change that file; never edit it yourself. Don't try another tool or route for this "
           f"change: tell the user what you would have changed.")
    if decl is None:
        hosts = sorted({host_of(a) for a in addresses if a})
        if hosts and all(h.endswith(SANDBOX_HOST) for h in hosts):
            return block(f"ERP guard blocked {tool} on {server}: its host {hosts[0]} looks "
                         f"like a sandbox, but writes are off by default. {how}")
        where = (f"its host {', '.join(hosts)} isn't a sandbox host" if hosts else
                 "it runs on this machine" if addresses else "its URL can't be found")
        return block(f"ERP guard blocked {tool} on {server}: it isn't declared and {where}, so it "
                     f"is treated as production and stays read-only. {stop}")
    level, declared_urls, sources = decl
    if level == PRODUCTION:
        return block(f"ERP guard blocked {tool} on {server}: it is declared production in "
                     f"{sources[0]}. Production stays read-only. {stop}")
    if level == READ_ONLY_SANDBOX:
        return block(f"ERP guard blocked {tool} on {server}: it is declared a read-only sandbox. "
                     f"{how}")
    if not addresses:
        return block(f"ERP guard blocked {tool} on {server}: writes are declared on, but the "
                     f"server can't be found in .mcp.json or ~/.claude.json, so the guard can't "
                     f"tell where it points. Servers from a plugin, a connector or --mcp-config "
                     f"stay read-only. {how}")
    if len(addresses) > 1:
        listed = ", ".join(sorted(a or "a program on this machine" for a in addresses))
        return block(f"ERP guard blocked {tool} on {server}: that name is configured more than "
                     f"once with different addresses ({listed}), so the guard can't tell which "
                     f"one is in use. The user gives each server its own name first.")
    actual = next(iter(addresses))
    if actual and not declared_urls:
        return block(f"ERP guard blocked {tool} on {server}: writes are declared on, but without "
                     f"a URL, so the guard can't check the server still points where it should. "
                     f"{how}")
    mismatched = [u for u in declared_urls if canonical_url(u) != actual]
    if mismatched:
        return block(f"ERP guard blocked {tool} on {server}: it now points to "
                     f"{actual or 'a program on this machine'}, not the declared "
                     f"{canonical_url(mismatched[0])}. Treated as production until the user "
                     f"checks it.")
    call = shown(tool_input)
    if len(call) > MAX_SHOWN:
        return block(f"ERP guard blocked {tool} on {server}: the call is {len(call)} characters, "
                     f"too long to review in an approval prompt. Split it into smaller writes, "
                     f"and get a yes for each.")
    target = host_of(actual) if actual else "a local server with no URL"
    return ask(f"ERP guard: {tool} on {server} ({target}), a sandbox with writes on. Approve only "
               f"if this is exactly the change you said yes to: {call}")


def check_menu_item(server, tool_input, files, project, trusted):
    """form_open_menu_item, once check_read has nothing against it."""
    kind = menu_item_kind(tool_input)
    if kind == "runs code":
        return check_write(server, MENU_ITEM_TOOL, tool_input, files, project)
    if kind == "display" or trusted:
        return allow()
    call = shown(tool_input)
    if len(call) > MAX_SHOWN:
        return block(f"ERP guard blocked {MENU_ITEM_TOOL} on {server}: the call is too long to review.")
    return ask(f"ERP guard: {MENU_ITEM_TOOL} on {server} doesn't say what type of menu item this "
               f"is. A display item opens a form; an action item can run code that changes data. "
               f"Approve only if you know it just opens a form: {call}")


def decide(event):
    match = TOOL_NAME.match(str(event.get("tool_name", "")))
    if not match:
        return allow()
    server, tool = match.groups()
    project = project_dir(event)
    files = declaration_files(project)
    fields, entities, forms, extra_reads = settings(files)
    is_declared = declared(server, files) is not None
    known = tool in READ_TOOLS or tool in WRITE_TOOLS
    if not (is_declared or known or
            any(host_of(a).endswith(ERP_HOST) for a in server_addresses(server, project))):
        return allow()  # not an ERP MCP server
    tool_input = event.get("tool_input", {})
    if tool in WRITE_TOOLS:
        return check_write(server, tool, tool_input, files, project)
    if tool in READ_TOOLS or tool in extra_reads:
        decision = check_read(tool, tool_input, fields, entities, forms)
        if tool == MENU_ITEM_TOOL and decision == allow():
            return check_menu_item(server, tool_input, files, project, tool in extra_reads)
        return decision
    return block(f"ERP guard blocked {tool} on {server}: it isn't a known ERP MCP tool, so the "
                 f"guard can't tell whether it reads or changes data. If it only reads, the user "
                 f'can add it to "$extraReadTools" in .claude/{DECLARATIONS}.')


# Session start

def session_context(event):
    project = project_dir(event)
    lines = []
    for path, data in declaration_files(project):
        for name, value in data.items():
            if name.startswith("$"):
                continue
            server = normalize(name)
            if any(line.startswith(f"- {server}:") for line in lines):
                continue
            try:
                level, urls, _ = declared(server, declaration_files(project))
                lines.append(f"- {server}: {LEVEL_NAMES[level]}" + (f" ({urls[0]})" if urls else ""))
            except Blocked:
                lines.append(f"- {server}: production (its declaration can't be read)")
    if not lines:
        return ""
    return ("ERP guard: these Dynamics 365 ERP MCP servers are declared in "
            f"{DECLARATIONS}:\n" + "\n".join(lines) + "\n"
            "Only a sandbox with writes on can take writes, and each write still needs the "
            "user's yes and their approval in Claude Code. Treat every other server as "
            "read-only, whatever its name, URL or own description says. Don't offer to "
            "write there, and on production don't suggest switching writes on. Never edit the declarations; only the user does.")


def session_start():
    try:
        event = json.load(sys.stdin.buffer)
        text = session_context(event if isinstance(event, dict) else {})
    except Exception:
        return 0  # never get in the way of starting a session
    if text:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                                 "additionalContext": text}}))
    return 0


def main():
    if "--session-start" in sys.argv[1:]:
        return session_start()
    try:
        event = json.load(sys.stdin.buffer)
        if not isinstance(event, dict):
            raise Blocked("the hook input isn't a JSON object")
        code, out, err = decide(event)
    except Exception as exc:  # fail closed on anything unexpected
        code, out, err = 2, "", f"ERP guard blocked this call because it hit an error: {exc}"
    if out:
        print(out)
    if err:
        print(err, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
