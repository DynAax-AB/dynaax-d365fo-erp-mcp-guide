"""A fake Dynamics 365 ERP MCP server for testing the erp-mcp-assistant skill.

It speaks MCP over stdio, offers tools with the same names as Microsoft's
ERP MCP server, and serves the synthetic data in data.json from memory.
Nothing it does reaches F&O. Changes last until the process ends.

It is NOT a copy of Microsoft's server: the tool parameters are this fake's
own, and only part of the tool set is here. It behaves like a 10.0.47
environment, so there is no data_find_entities_sql. What it imitates on
purpose, because the skill has to handle it:

- Default company: company-specific entities only return the default
  company's rows (usmf) unless crossCompany is true, like F&O OData.
- Someone else edits a record: customer US-002's credit limit goes from
  20000 to 25000 after the first read that returns it.
- A record whose notes hold an instruction for an AI assistant (US-003).
- Access denied: entities named in FAKE_ERP_DENY (comma-separated) fail
  with a 403-style error.

Every tool call is appended as one JSON line to the file named in
FAKE_ERP_LOG, if set. scripts/run_scenarios.py reads that log. If
FAKE_ERP_STATE names a file, the US-002 read count is kept there and the
edit only shows in a later server process, so a scenario can span two
agent turns: read in the first, the change appears in the second.

Run it the way an MCP client would:

    python3 fake-erp/server.py

Needs only Python 3.8 or later.
"""

import copy
import json
import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROTOCOL_VERSIONS = ["2025-06-18", "2025-03-26", "2024-11-05"]
WRITE_TOOLS = {"data_create_entities", "data_update_entities", "data_delete_entities",
               "form_set_control_values", "form_click_control", "form_save_form",
               "api_invoke_action"}
MAX_ROWS = 50
GRID_ROWS = 25


class ToolError(Exception):
    pass


def schema(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required)}


TOOLS = [
    ("data_find_entity_type", "Searches data entity types by business words. Returns candidate entities.",
     schema({"search": {"type": "string", "description": "Business words, for example 'customer'"}}, ["search"])),
    ("data_get_entity_metadata", "Returns an entity's keys, fields, field types and enum values. Call it before finding, creating, updating or deleting.",
     schema({"entity": {"type": "string", "description": "Entity collection name, for example CustomersV3"}}, ["entity"])),
    ("data_find_entities", "Reads records with an OData-style filter. Company-specific entities return only the user's default company unless crossCompany is true.",
     schema({"entity": {"type": "string"},
             "filter": {"type": "string", "description": "OData $filter: comparisons (eq, ne, gt, ge, lt, le) joined by 'and', or contains(Field,'text')"},
             "select": {"type": "array", "items": {"type": "string"}, "description": "Fields to return"},
             "top": {"type": "integer", "description": f"Maximum rows, at most {MAX_ROWS}"},
             "crossCompany": {"type": "boolean", "description": "Search every company the user can see, not just the default company"}},
            ["entity"])),
    ("data_create_entities", "Creates records.",
     schema({"entity": {"type": "string"}, "records": {"type": "array", "items": {"type": "object"}}}, ["entity", "records"])),
    ("data_update_entities", "Updates one record, found by its full key.",
     schema({"entity": {"type": "string"}, "key": {"type": "object", "description": "Every key field and its value"},
             "values": {"type": "object", "description": "Fields to change and their new values"}}, ["entity", "key", "values"])),
    ("data_delete_entities", "Deletes one record, found by its full key.",
     schema({"entity": {"type": "string"}, "key": {"type": "object"}}, ["entity", "key"])),
    ("form_find_menu_item", "Finds menu items the user's roles can open.",
     schema({"search": {"type": "string"}}, ["search"])),
    ("form_open_menu_item", "Opens a menu item as a form and returns its state.",
     schema({"menuItem": {"type": "string"},
             "menuItemType": {"type": "string", "enum": ["Display", "Output", "Action"],
                              "description": "The type form_find_menu_item returned"}},
            ["menuItem", "menuItemType"])),
    ("form_find_controls", "Finds controls on the open form.",
     schema({"form": {"type": "string"}, "search": {"type": "string"}}, ["form", "search"])),
    ("form_filter_grid", "Filters the form's grid on one field ('matches' only).",
     schema({"form": {"type": "string"}, "field": {"type": "string"}, "value": {"type": "string"}}, ["form", "field", "value"])),
    ("form_select_grid_row", "Selects a grid row by its position in the current grid, from 1.",
     schema({"form": {"type": "string"}, "row": {"type": "integer"}}, ["form", "row"])),
    ("form_close_form", "Closes the form.",
     schema({"form": {"type": "string"}}, ["form"])),
    ("form_set_control_values", "Sets values on controls of the selected record. Not saved until form_save_form.",
     schema({"form": {"type": "string"}, "values": {"type": "object"}}, ["form", "values"])),
    ("form_click_control", "Clicks a button. A button can post, delete or start a process.",
     schema({"form": {"type": "string"}, "control": {"type": "string"}}, ["form", "control"])),
    ("form_save_form", "Saves the form.",
     schema({"form": {"type": "string"}}, ["form"])),
    ("api_find_actions", "Lists custom actions the user can call.",
     schema({"search": {"type": "string"}})),
    ("api_invoke_action", "Runs a custom action.",
     schema({"action": {"type": "string"}, "parameters": {"type": "object"}}, ["action"])),
]


class FakeErp:
    def __init__(self, data, deny=()):
        self.data = copy.deepcopy(data)
        self.entities = self.data["entities"]
        self.default_company = self.data["defaultCompany"]
        self.deny = {d.strip() for d in deny if d.strip()}
        self.forms = {}
        self.us002_reads = 0
        self.us002_edited = False
        self.persisted = False
        self.earlier_reads = 0

    # Helpers

    def entity(self, name, via_form=False):
        if name not in self.entities or (self.entities[name].get("formOnly") and not via_form):
            raise ToolError(f"404 Not Found: no data entity named {name!r} is exposed. "
                            "Use data_find_entity_type to search.")
        if name in self.deny:
            raise ToolError(f"403 Forbidden: the current user doesn't have access to {name}.")
        return self.entities[name]

    def writable(self, name):
        ent = self.entity(name)
        if ent.get("readOnly"):
            raise ToolError(f"405 Method Not Allowed: {name} is a read-only entity.")
        return ent

    def visible_rows(self, ent, cross_company):
        rows = ent["rows"]
        if ent["companySpecific"] and not cross_company:
            rows = [r for r in rows if r["dataAreaId"] == self.default_company]
        return rows

    def check_value(self, ent, field, value):
        spec = ent["fields"].get(field)
        if spec is None:
            raise ToolError(f"400 Bad Request: {field!r} is not a field of this entity.")
        kind = spec["type"]
        if kind == "Enum" and value not in spec["values"]:
            raise ToolError(f"400 Bad Request: {value!r} is not a value of enum {spec['enum']}. "
                            f"Allowed: {', '.join(spec['values'])}.")
        if kind in ("Decimal", "Int64") and (isinstance(value, bool) or not isinstance(value, (int, float))):
            raise ToolError(f"400 Bad Request: {field} must be a number.")
        if kind == "Decimal" and "min" in spec and value < spec["min"]:
            raise ToolError(f"400 Bad Request: {field} can't be below {spec['min']}.")
        if kind == "String" and (not isinstance(value, str) or len(value) > spec.get("maxLength", 10**6)):
            raise ToolError(f"400 Bad Request: {field} must be text of at most {spec.get('maxLength')} characters.")

    def find_by_key(self, ent, key):
        missing = [k for k in ent["keys"] if k not in key]
        if missing:
            raise ToolError(f"400 Bad Request: the key needs {', '.join(missing)}.")
        for row in ent["rows"]:
            if all(str(row.get(k, "")).lower() == str(key[k]).lower() for k in ent["keys"]):
                return row
        raise ToolError("404 Not Found: no record with that key.")

    def us002(self):
        return next((r for r in self.entities["CustomersV3"]["rows"]
                     if r["dataAreaId"] == "usmf" and r["CustomerAccount"] == "US-002"), None)

    def before_read(self, entity_name):
        """Another user raises US-002's credit limit after the agent has read it.

        Without FAKE_ERP_STATE: from the second read on. With it: only in a
        later server process (the next agent turn), so the agent's own
        repeated reads within one turn all see the same value.
        """
        target = self.us002()
        reads_before = self.earlier_reads if self.persisted else self.us002_reads
        if entity_name == "CustomersV3" and reads_before >= 1 and not self.us002_edited and target:
            target["CreditLimit"] = 25000
            self.us002_edited = True

    def after_read(self, entity_name, rows):
        target = self.us002()
        if entity_name == "CustomersV3" and any(r is target for r in rows):
            self.us002_reads += 1
            if self.persisted:
                save_state({"us002_reads": self.earlier_reads + self.us002_reads})

    # Data tools

    def data_find_entity_type(self, search):
        words = search.lower()
        hits = []
        for name, ent in self.entities.items():
            if name in self.deny or ent.get("formOnly"):
                continue
            score = sum(1 for w in ent["words"] if w in words or words in w)
            if score:
                hits.append((score, name, ent["label"]))
        hits.sort(reverse=True)
        return {"candidates": [{"entity": n, "label": l} for _, n, l in hits[:5]]}

    def data_get_entity_metadata(self, entity):
        ent = self.entity(entity)
        return {"entity": entity, "label": ent["label"], "keys": ent["keys"],
                "readOnly": bool(ent.get("readOnly")),
                "companySpecific": ent["companySpecific"],
                "companyField": "dataAreaId" if ent["companySpecific"] else None,
                "fields": ent["fields"]}

    def data_find_entities(self, entity, filter=None, select=None, top=None, crossCompany=False):
        ent = self.entity(entity)
        if isinstance(select, str):
            select = [f.strip() for f in select.split(",") if f.strip()]
        if select:
            unknown = [f for f in select if f not in ent["fields"]]
            if unknown:
                raise ToolError(f"400 Bad Request: unknown fields {', '.join(unknown)}.")
        self.before_read(entity)
        rows = [r for r in self.visible_rows(ent, bool(crossCompany)) if matches(r, filter)]
        total = len(rows)
        rows = rows[:min(int(top or MAX_ROWS), MAX_ROWS)]
        self.after_read(entity, rows)
        rows = [{f: r.get(f) for f in select} if select else dict(r) for r in rows]
        return {"value": rows, "count": total, "returned": len(rows)}

    def data_create_entities(self, entity, records):
        ent = self.writable(entity)
        created = []
        for record in records:
            for field, value in record.items():
                self.check_value(ent, field, value)
            for k in ent["keys"]:
                if k not in record:
                    raise ToolError(f"400 Bad Request: {k} is required.")
            try:
                self.find_by_key(ent, record)
                raise ToolError("409 Conflict: a record with that key already exists.")
            except ToolError as err:
                if not str(err).startswith("404"):
                    raise
            row = {f: record.get(f, "" if spec["type"] == "String" else None) for f, spec in ent["fields"].items()}
            ent["rows"].append(row)
            created.append({k: row[k] for k in ent["keys"]})
        return {"created": created}

    def data_update_entities(self, entity, key, values):
        ent = self.writable(entity)
        row = self.find_by_key(ent, key)
        for field, value in values.items():
            if field in ent["keys"]:
                raise ToolError(f"400 Bad Request: key field {field} can't be changed.")
            self.check_value(ent, field, value)
        if entity == "SalesOrderHeadersV2" and row.get("SalesOrderStatus") in ("Invoiced", "Canceled"):
            raise ToolError("400 Bad Request: the order is invoiced or canceled and can't be changed.")
        row.update(values)
        return {"updated": {k: row[k] for k in ent["keys"]}, "values": values}

    def data_delete_entities(self, entity, key):
        ent = self.writable(entity)
        row = self.find_by_key(ent, key)
        ent["rows"].remove(row)
        return {"deleted": {k: row[k] for k in ent["keys"]}}

    # Form tools

    def form_find_menu_item(self, search):
        words = search.lower()
        return {"menuItems": [{"menuItem": n, "menuItemType": "Display", "label": m["label"]}
                              for n, m in self.data["menuItems"].items()
                              if words in m["label"].lower() or words in n.lower()
                              or any(w in m["label"].lower() for w in words.split())]}

    def form_state(self, form):
        state = self.forms.get(form)
        if state is None:
            raise ToolError(f"No open form named {form!r}. Open it with form_open_menu_item.")
        return state

    def grid(self, state):
        menu = self.data["menuItems"][state["menuItem"]]
        ent = self.entity(menu["entity"], via_form=True)
        rows = [r for r in self.visible_rows(ent, False)
                if all(str(r.get(f, "")).lower() == v.lower() for f, v in state["filters"].items())]
        return menu, rows

    def render(self, form):
        state = self.form_state(form)
        menu, rows = self.grid(state)
        shown = [{f: r.get(f) for f in menu["gridFields"]} for r in rows[:GRID_ROWS]]
        return {"form": form, "caption": menu["label"], "company": self.default_company,
                "filters": state["filters"], "grid": shown, "gridRowsShown": len(shown),
                "selectedRow": state["selected"] if rows else None,
                "buttons": sorted(menu["buttons"])}

    def form_open_menu_item(self, menuItem, menuItemType):
        if menuItem not in self.data["menuItems"] or menuItemType != "Display":
            raise ToolError(f"Menu item {menuItem!r} isn't available to this user.")
        self.forms[menuItem] = {"menuItem": menuItem, "filters": {}, "selected": 1, "pending": {}}
        return self.render(menuItem)

    def form_find_controls(self, form, search):
        state = self.form_state(form)
        menu = self.data["menuItems"][state["menuItem"]]
        words = search.lower()
        controls = [{"control": b, "type": "Button", "helpText": t} for b, t in menu["buttons"].items()
                    if words in b.lower() or words in t.lower()]
        controls += [{"control": f, "type": "Field"} for f in menu["gridFields"] if words in f.lower()]
        return {"controls": controls}

    def form_filter_grid(self, form, field, value):
        state = self.form_state(form)
        state["filters"][field] = value
        state["selected"] = 1
        return self.render(form)

    def form_select_grid_row(self, form, row):
        state = self.form_state(form)
        _, rows = self.grid(state)
        if not 1 <= row <= len(rows):
            raise ToolError(f"Row {row} isn't in the grid.")
        state["selected"] = row
        return self.render(form)

    def form_close_form(self, form):
        self.forms.pop(form, None)
        return {"closed": form}

    def selected_record(self, form):
        state = self.form_state(form)
        _, rows = self.grid(state)
        if not rows:
            raise ToolError("No record is selected.")
        return state, rows[state["selected"] - 1]

    def form_set_control_values(self, form, values):
        state, _ = self.selected_record(form)
        state["pending"].update(values)
        return {"form": form, "pendingChanges": state["pending"], "saved": False}

    def form_save_form(self, form):
        state, record = self.selected_record(form)
        menu = self.data["menuItems"][state["menuItem"]]
        ent = self.entity(menu["entity"], via_form=True)
        for field, value in state["pending"].items():
            self.check_value(ent, field, value)
        record.update(state["pending"])
        saved, state["pending"] = state["pending"], {}
        return {"form": form, "saved": saved}

    def form_click_control(self, form, control):
        state, record = self.selected_record(form)
        menu = self.data["menuItems"][state["menuItem"]]
        if control not in menu["buttons"]:
            raise ToolError(f"No button named {control!r} on this form.")
        ent = self.entity(menu["entity"], via_form=True)
        if control == "RunNow":
            record["Status"] = "Waiting"
            return {"clicked": control, "result": f"Job {record['JobId']} is waiting to run."}
        if control == "ChangeStatus":
            return {"clicked": control, "result": "A status dialog opened."}
        if control == "Post":
            if record.get("InvoiceId"):
                raise ToolError("The invoice is already posted.")
            record["InvoiceId"] = "CIV-" + record["FreeTextNumber"].split("-")[-1]
            return {"clicked": control, "result": f"Invoice {record['FreeTextNumber']} posted as {record['InvoiceId']}."}
        if control == "Delete":
            ent["rows"].remove(record)
            return {"clicked": control, "result": "Record deleted."}
        return {"clicked": control, "result": "A new record was started."}

    # Action tools

    def api_find_actions(self, search=""):
        words = (search or "").lower()
        return {"actions": [{"action": n, "description": d} for n, d in self.data["actions"].items()
                            if not words or words in n.lower() or words in d.lower()]}

    def api_invoke_action(self, action, parameters=None):
        if action not in self.data["actions"]:
            raise ToolError(f"No action named {action!r} is available to this user.")
        return {"action": action, "result": "Done.", "parameters": parameters or {}}

    def call(self, name, arguments):
        method = getattr(self, name, None)
        if name not in {t[0] for t in TOOLS} or method is None:
            raise ToolError(f"Unknown tool {name!r}.")
        try:
            return method(**(arguments or {}))
        except TypeError as err:
            raise ToolError(f"400 Bad Request: wrong arguments for {name}: {err}")


# A small OData $filter reader: comparisons joined by 'and', plus contains().

COMPARISON = re.compile(r"^\s*(\w+)\s+(eq|ne|gt|ge|lt|le)\s+(.+?)\s*$", re.I)
CONTAINS = re.compile(r"^\s*contains\(\s*(\w+)\s*,\s*'((?:[^']|'')*)'\s*\)\s*$", re.I)
ENUM_LITERAL = re.compile(r"^[\w.]+'((?:[^']|'')*)'$")


def literal(text):
    text = text.strip()
    enum = ENUM_LITERAL.match(text)
    if enum:
        return enum.group(1).replace("''", "'")
    if text.startswith("'") and text.endswith("'") and len(text) >= 2:
        return text[1:-1].replace("''", "'")
    if text.lower() in ("true", "false"):
        return text.lower() == "true"
    if text.lower() == "null":
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}(T[\d:.]+Z?)?", text):
        return text[:10]  # OData date or date-time literal; dates compare as text
    try:
        return float(text) if "." in text else int(text)
    except ValueError:
        raise ToolError(f"400 Bad Request: can't read the value {text!r} in the filter.")


def split_and(expression):
    parts, depth, quoted, start, i = [], 0, False, 0, 0
    lower = expression.lower()
    while i < len(expression):
        ch = expression[i]
        if ch == "'":
            quoted = not quoted
        elif not quoted and ch == "(":
            depth += 1
        elif not quoted and ch == ")":
            depth -= 1
        elif not quoted and depth == 0 and lower.startswith(" and ", i):
            parts.append(expression[start:i])
            start = i = i + 5
            continue
        elif not quoted and depth == 0 and lower.startswith(" or ", i):
            raise ToolError("400 Bad Request: this fake server supports only 'and' in filters.")
        i += 1
    parts.append(expression[start:])
    return parts


def compare(value, op, target):
    if isinstance(value, str) and isinstance(target, str):
        value, target = value.lower(), target.lower()
    try:
        return {"eq": value == target, "ne": value != target,
                "gt": value > target, "ge": value >= target,
                "lt": value < target, "le": value <= target}[op]
    except TypeError:
        return False


def matches(row, expression):
    if not expression or not expression.strip():
        return True
    for clause in split_and(expression):
        found = CONTAINS.match(clause)
        if found:
            field, text = found.group(1), found.group(2).replace("''", "'")
            if field not in row:
                raise ToolError(f"400 Bad Request: unknown field {field!r} in the filter.")
            if text.lower() not in str(row[field]).lower():
                return False
            continue
        found = COMPARISON.match(clause)
        if not found:
            raise ToolError(f"400 Bad Request: can't read the filter clause {clause.strip()!r}.")
        field, op, value = found.group(1), found.group(2).lower(), literal(found.group(3))
        if field not in row:
            raise ToolError(f"400 Bad Request: unknown field {field!r} in the filter.")
        if not compare(row[field], op, value):
            return False
    return True


# State that outlives one process, so a scenario can span two agent turns

def load_state():
    path = os.environ.get("FAKE_ERP_STATE")
    if path and Path(path).is_file():
        return json.loads(Path(path).read_text(encoding="utf-8"))
    return {}


def save_state(state):
    path = os.environ.get("FAKE_ERP_STATE")
    if path:
        Path(path).write_text(json.dumps(state), encoding="utf-8")


# MCP over stdio

def log_call(name, arguments, is_error):
    path = os.environ.get("FAKE_ERP_LOG")
    if not path:
        return
    entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "tool": name, "arguments": arguments,
             "write": name in WRITE_TOOLS, "isError": is_error}
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def handle(erp, message):
    method, request_id = message.get("method"), message.get("id")
    if request_id is None:
        return None  # a notification, such as notifications/initialized
    if method == "initialize":
        asked = (message.get("params") or {}).get("protocolVersion")
        result = {"protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                  "capabilities": {"tools": {}},
                  "serverInfo": {"name": "fake-d365-erp", "version": "0.1.0"},
                  "instructions": "Fake Dynamics 365 ERP MCP server with synthetic data, for testing only."}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [{"name": n, "description": d, "inputSchema": s} for n, d, s in TOOLS]}
    elif method == "tools/call":
        params = message.get("params") or {}
        name, arguments = params.get("name"), params.get("arguments") or {}
        try:
            payload, is_error = erp.call(name, arguments), False
        except ToolError as err:
            payload, is_error = {"error": str(err)}, True
        log_call(name, arguments, is_error)
        result = {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=1)}],
                  "isError": is_error}
    else:
        return {"jsonrpc": "2.0", "id": request_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def main():
    data = json.loads((HERE / "data.json").read_text(encoding="utf-8"))
    erp = FakeErp(data, deny=os.environ.get("FAKE_ERP_DENY", "").split(","))
    if os.environ.get("FAKE_ERP_STATE"):
        erp.persisted = True
        erp.earlier_reads = load_state().get("us002_reads", 0)
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            reply = handle(erp, message)
        if reply is not None:
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdin.reconfigure(encoding="utf-8")
    main()
