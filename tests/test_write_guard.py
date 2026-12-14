"""Tests for hooks/erp_write_guard.py and hooks/run_guard.sh.

Run from the repository folder:

    python3 tests/test_write_guard.py

Needs only Python 3.8 or later. The wrapper tests also need bash.
"""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUARD = ROOT / "hooks" / "erp_write_guard.py"
WRAPPER = ROOT / "hooks" / "run_guard.sh"
HOOKS_FILE = ROOT / "hooks" / "hooks.json"
TOOLS_FILE = ROOT / "skills" / "erp-mcp-assistant" / "references" / "erp-mcp-tools.md"

SANDBOX_URL = "https://contoso-uat.sandbox.operations.dynamics.com/mcp"
PRODUCTION_URL = "https://contoso.operations.dynamics.com/mcp"
WRITES_ON = {"type": "sandbox", "writes": True, "url": SANDBOX_URL}


def documented_tools():
    return dict(re.findall(r"^\| `([a-z_]+)` \| .+ \| (Read|Write)\b",
                           TOOLS_FILE.read_text(encoding="utf-8"), re.M))


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.project = self.tmp / "project"
        self.home = self.tmp / "home"
        (self.project / ".claude").mkdir(parents=True)
        (self.home / ".claude").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    def server(self, name, url):
        path = self.project / ".mcp.json"
        servers = json.loads(path.read_text(encoding="utf-8"))["mcpServers"] if path.exists() else {}
        servers[name] = {"type": "http", "url": url}
        self.write(path, {"mcpServers": servers})

    def local_server(self, name, args=("server.py",), env=None):
        path = self.project / ".mcp.json"
        servers = json.loads(path.read_text(encoding="utf-8"))["mcpServers"] if path.exists() else {}
        servers[name] = {"type": "stdio", "command": "python3", "args": list(args), "env": env or {}}
        self.write(path, {"mcpServers": servers})

    def declare(self, data, where="project"):
        folder = self.project / ".claude" if where == "project" else self.home / ".claude"
        self.write(folder / "erp-mcp-environments.json", data)

    def run_guard(self, tool, tool_input=None, command=None, extra_args=()):
        event = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": str(self.project),
                 "tool_input": {"entity": "CustomersV3", "values": {"CreditLimit": 50000}}
                 if tool_input is None else tool_input}
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), CLAUDE_PROJECT_DIR=str(self.project))
        command = (command or [sys.executable, str(GUARD)]) + list(extra_args)
        return subprocess.run(command, input=json.dumps(event), capture_output=True, text=True,
                              env=env, timeout=60)

    def assertPasses(self, result):
        self.assertEqual((result.returncode, result.stdout.strip()), (0, ""), result.stderr)

    def assertAsks(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        decision = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(decision["permissionDecision"], "ask")
        return decision["permissionDecisionReason"]

    def assertBlocks(self, result):
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertEqual(result.stdout.strip(), "")
        self.assertIn("blocked", result.stderr)
        return result.stderr

    # Which calls it acts on

    def test_non_erp_tools_pass(self):
        self.server("other", "https://example.com/mcp")
        self.assertPasses(self.run_guard("mcp__other__search_docs"))
        self.assertPasses(self.run_guard("Bash"))

    def test_reads_pass_even_on_production(self):
        self.server("prod", PRODUCTION_URL)
        for tool in ["data_find_entities", "data_get_entity_metadata", "form_find_menu_item"]:
            with self.subTest(tool=tool):
                self.assertPasses(self.run_guard(f"mcp__prod__{tool}", {"entity": "CustomersV3"}))

    # Writes: off by default

    def test_sandbox_host_is_read_only_without_declaration(self):
        self.server("uat", SANDBOX_URL)
        reason = self.assertBlocks(self.run_guard("mcp__uat__data_update_entities"))
        self.assertIn("writes are off by default", reason)
        self.assertIn("never edit it yourself", reason)

    def test_plain_sandbox_declaration_is_read_only(self):
        self.server("uat", SANDBOX_URL)
        self.declare({"uat": "sandbox"})
        self.assertIn("read-only sandbox", self.assertBlocks(self.run_guard("mcp__uat__data_update_entities")))

    def test_production_host_blocks(self):
        self.server("prod", PRODUCTION_URL)
        self.assertIn("treated as production", self.assertBlocks(self.run_guard("mcp__prod__data_update_entities")))

    def test_unknown_server_blocks(self):
        self.assertIn("can't be found", self.assertBlocks(self.run_guard("mcp__mystery__data_update_entities")))

    # Writes: the one way through

    def test_writes_on_with_matching_url_asks(self):
        self.server("uat", SANDBOX_URL)
        self.declare({"uat": WRITES_ON})
        reason = self.assertAsks(self.run_guard("mcp__uat__data_update_entities"))
        self.assertIn("contoso-uat.sandbox.operations.dynamics.com", reason)
        self.assertIn("50000", reason)

    def test_every_write_tool_needs_the_same(self):
        self.server("uat", SANDBOX_URL)
        self.declare({"uat": WRITES_ON})
        for tool, kind in documented_tools().items():
            if kind == "Write":
                with self.subTest(tool=tool):
                    self.assertAsks(self.run_guard(f"mcp__uat__{tool}"))

    def test_url_comparison_ignores_case_default_port_and_trailing_slash(self):
        self.server("uat", "HTTPS://Contoso-UAT.sandbox.operations.dynamics.com:443/mcp/")
        self.declare({"uat": WRITES_ON})
        self.assertAsks(self.run_guard("mcp__uat__data_update_entities"))

    def test_alias_repointed_to_production_blocks(self):
        self.server("uat", PRODUCTION_URL)
        self.declare({"uat": WRITES_ON})
        reason = self.assertBlocks(self.run_guard("mcp__uat__data_update_entities"))
        self.assertIn("now points to https://contoso.operations.dynamics.com/mcp", reason)

    def test_lookalike_url_blocks(self):
        self.server("uat", "https://contoso-uat.sandbox.operations.dynamics.com.evil.example/mcp")
        self.declare({"uat": WRITES_ON})
        self.assertBlocks(self.run_guard("mcp__uat__data_update_entities"))

    def test_writes_on_without_url_blocks_a_remote_server(self):
        self.server("uat", SANDBOX_URL)
        self.declare({"uat": {"type": "sandbox", "writes": True}})
        self.assertIn("without a URL", self.assertBlocks(self.run_guard("mcp__uat__data_update_entities")))

    def test_declared_url_but_server_url_unknown_blocks(self):
        self.declare({"uat": WRITES_ON})
        self.assertBlocks(self.run_guard("mcp__uat__data_update_entities"))

    def test_local_server_without_url_can_take_writes(self):
        self.local_server("fake-erp")
        self.declare({"fake-erp": {"type": "sandbox", "writes": True}})
        self.assertIn("local server", self.assertAsks(self.run_guard("mcp__fake-erp__data_update_entities")))

    def test_stricter_declaration_wins(self):
        self.server("uat", SANDBOX_URL)
        self.declare({"uat": WRITES_ON})
        self.declare({"uat": "sandbox"}, where="user")
        self.assertBlocks(self.run_guard("mcp__uat__data_update_entities"))
        self.declare({"uat": "production"}, where="user")
        self.assertIn("declared production", self.assertBlocks(self.run_guard("mcp__uat__data_update_entities")))

    def test_writes_must_be_exactly_true(self):
        self.server("uat", SANDBOX_URL)
        self.declare({"uat": {"type": "sandbox", "writes": "yes", "url": SANDBOX_URL}})
        self.assertBlocks(self.run_guard("mcp__uat__data_update_entities"))

    def test_unknown_type_blocks(self):
        self.server("uat", SANDBOX_URL)
        self.declare({"uat": {"type": "test", "writes": True, "url": SANDBOX_URL}})
        self.assertBlocks(self.run_guard("mcp__uat__data_update_entities"))

    def test_server_names_are_normalized(self):
        self.server("d365 erp.uat", SANDBOX_URL)
        self.declare({"d365 erp.uat": WRITES_ON})
        self.assertAsks(self.run_guard("mcp__d365_erp_uat__data_update_entities"))

    def test_server_in_user_config_is_found(self):
        self.write(self.home / ".claude.json", {"projects": {str(self.project): {
            "mcpServers": {"uat": {"type": "http", "url": PRODUCTION_URL}}}}})
        self.declare({"uat": WRITES_ON})
        self.assertIn("now points to", self.assertBlocks(self.run_guard("mcp__uat__data_update_entities")))

    def test_write_too_long_to_review_blocks(self):
        self.local_server("fake-erp")
        self.declare({"fake-erp": {"type": "sandbox", "writes": True}})
        reason = self.assertBlocks(self.run_guard("mcp__fake-erp__data_create_entities", {"rows": ["x" * 50] * 100}))
        self.assertIn("too long to review", reason)

    def test_prompt_shows_the_whole_write(self):
        self.local_server("fake-erp")
        self.declare({"fake-erp": {"type": "sandbox", "writes": True}})
        reason = self.assertAsks(self.run_guard("mcp__fake-erp__data_update_entities",
                                                {"a": "x" * 700, "values": {"CreditLimit": 999999}}))
        self.assertIn("999999", reason)

    def test_server_missing_from_every_config_blocks(self):
        self.declare({"uat": {"type": "sandbox", "writes": True}})
        reason = self.assertBlocks(self.run_guard("mcp__uat__data_update_entities"))
        self.assertIn("can't be found", reason)

    def test_same_name_with_two_addresses_blocks(self):
        self.declare({"uat": WRITES_ON})
        for scope in ({"projects": {str(self.project): {"mcpServers": {"uat": {"url": PRODUCTION_URL}}}}},
                      {"mcpServers": {"uat": {"url": PRODUCTION_URL}}},
                      {"mcpServers": {"uat": {"command": "python3", "args": ["server.py"]}}}):
            with self.subTest(scope=scope):
                self.server("uat", SANDBOX_URL)
                self.write(self.home / ".claude.json", scope)
                reason = self.assertBlocks(self.run_guard("mcp__uat__data_update_entities"))
                self.assertIn("more than once", reason)

    def test_same_name_with_the_same_address_asks(self):
        self.declare({"uat": WRITES_ON})
        self.server("uat", SANDBOX_URL)
        self.write(self.home / ".claude.json", {"mcpServers": {"uat": {"url": SANDBOX_URL + "/"}}})
        self.assertAsks(self.run_guard("mcp__uat__data_update_entities"))

    def test_local_proxy_is_checked_by_the_url_it_connects_to(self):
        self.local_server("uat", ["-y", "mcp-remote", PRODUCTION_URL])
        self.declare({"uat": {"type": "sandbox", "writes": True}})
        self.assertIn("without a URL", self.assertBlocks(self.run_guard("mcp__uat__data_update_entities")))
        self.declare({"uat": WRITES_ON})
        self.assertIn("now points to", self.assertBlocks(self.run_guard("mcp__uat__data_update_entities")))
        self.local_server("uat", ["server.py"], env={"ERP_URL": PRODUCTION_URL})
        self.assertIn("now points to", self.assertBlocks(self.run_guard("mcp__uat__data_update_entities")))
        self.local_server("uat", ["-y", "mcp-remote", SANDBOX_URL])
        self.assertAsks(self.run_guard("mcp__uat__data_update_entities"))

    def test_url_with_an_environment_variable(self):
        os.environ["TEST_ERP_URL"] = SANDBOX_URL
        self.addCleanup(os.environ.pop, "TEST_ERP_URL")
        self.declare({"uat": WRITES_ON})
        self.server("uat", "${TEST_ERP_URL}")
        self.assertAsks(self.run_guard("mcp__uat__data_update_entities"))
        self.server("uat", "${TEST_ERP_MISSING:-" + PRODUCTION_URL + "}")
        self.assertBlocks(self.run_guard("mcp__uat__data_update_entities"))
        self.server("uat", "${TEST_ERP_MISSING}")
        self.assertBlocks(self.run_guard("mcp__uat__data_update_entities"))

    def test_prompt_spells_out_invisible_characters(self):
        self.server("uat", SANDBOX_URL)
        self.declare({"uat": WRITES_ON})
        reason = self.assertAsks(self.run_guard("mcp__uat__data_update_entities", {"note": "a\u202eb"}))
        self.assertIn("a\\u202eb", reason)

    def test_server_names_with_double_underscores(self):
        for name, prefix in (("erp__prod", "erp__prod"), ("D365 (PROD)", "D365__PROD_")):
            with self.subTest(name=name):
                self.server(name, PRODUCTION_URL)
                self.declare({name: "production"})
                self.assertIn("declared production",
                              self.assertBlocks(self.run_guard(f"mcp__{prefix}__data_delete_entities")))
                self.assertBlocks(self.run_guard(f"mcp__{prefix}__data_purge_entities", {}))

    # Menu items: a display item opens a form, an action item can run code

    def test_display_menu_item_is_a_read(self):
        self.server("prod", PRODUCTION_URL)
        self.assertPasses(self.run_guard("mcp__prod__form_open_menu_item",
                                         {"menuItem": "CustTableListPage", "menuItemType": "Display"}))

    def test_action_and_output_menu_items_follow_the_write_rules(self):
        self.server("prod", PRODUCTION_URL)
        self.server("uat", SANDBOX_URL)
        self.declare({"uat": WRITES_ON})
        for kind in ("Action", "Output", "MenuItemAction"):
            tool_input = {"name": "SalesFormLetterInvoice", "type": kind}
            with self.subTest(kind=kind):
                self.assertBlocks(self.run_guard("mcp__prod__form_open_menu_item", tool_input))
                self.assertAsks(self.run_guard("mcp__uat__form_open_menu_item", tool_input))

    def test_menu_item_of_unknown_type_asks(self):
        self.server("prod", PRODUCTION_URL)
        for tool_input in ({"menuItem": "SalesTableListPage"}, {"menuItem": "SalesTableListPage", "type": 2}):
            with self.subTest(tool_input=tool_input):
                reason = self.assertAsks(self.run_guard("mcp__prod__form_open_menu_item", tool_input))
                self.assertIn("SalesTableListPage", reason)

    # Unknown tools

    def test_unknown_tool_on_erp_server_blocks(self):
        self.server("uat", SANDBOX_URL)
        self.declare({"uat": WRITES_ON})
        reason = self.assertBlocks(self.run_guard("mcp__uat__data_purge_entities", {}))
        self.assertIn("isn't a known ERP MCP tool", reason)

    def test_unknown_tool_on_dynamics_host_blocks_without_declaration(self):
        self.server("prod", PRODUCTION_URL)
        self.assertBlocks(self.run_guard("mcp__prod__api_run_everything", {}))

    def test_extra_read_tools_pass(self):
        self.server("uat", SANDBOX_URL)
        self.declare({"uat": "sandbox", "$extraReadTools": ["data_count_entities"]})
        self.assertPasses(self.run_guard("mcp__uat__data_count_entities", {"entity": "CustomersV3"}))

    def test_a_write_tool_cant_be_listed_as_a_read(self):
        self.server("prod", PRODUCTION_URL)
        self.declare({"prod": "production", "$extraReadTools": ["data_delete_entities"]})
        self.assertBlocks(self.run_guard("mcp__prod__data_delete_entities"))

    def test_menu_items_can_be_trusted_but_not_actions(self):
        self.server("prod", PRODUCTION_URL)
        self.declare({"$extraReadTools": ["form_open_menu_item"]})
        self.assertPasses(self.run_guard("mcp__prod__form_open_menu_item", {"menuItem": "SalesTableListPage"}))
        self.assertBlocks(self.run_guard("mcp__prod__form_open_menu_item",
                                         {"menuItem": "SalesFormLetterInvoice", "type": "Action"}))

    # Sensitive data

    def test_a_project_cant_empty_the_users_list(self):
        self.server("uat", SANDBOX_URL)
        self.declare({"$sensitiveFields": []})
        self.declare({"$sensitiveFields": ["CreditLimit"]}, where="user")
        self.assertBlocks(self.run_guard("mcp__uat__data_find_entities",
                                         {"entity": "CustomersV3", "select": ["CreditLimit"]}))

    def test_quoted_values_are_not_field_names(self):
        self.server("uat", SANDBOX_URL)
        self.assertPasses(self.run_guard("mcp__uat__data_find_entities",
                                         {"entity": "CustomersV3", "filter": "OrganizationName eq 'Shiban Bankaccounts'"}))
        self.assertBlocks(self.run_guard("mcp__uat__data_find_entities",
                                         {"entity": "X", "filter": "Name eq 'it''s' and IBAN ne ''"}))
        self.assertBlocks(self.run_guard("mcp__uat__data_find_entities",
                                         {"a": "customer's", "select": "IBAN", "b": "it's"}))

    def test_sensitive_field_blocks_the_read(self):
        self.server("uat", SANDBOX_URL)
        for tool_input in [{"entity": "VendorBankAccounts", "select": ["VendorAccountNumber", "IBAN"]},
                           {"query": "SELECT VendorAccountNumber, BankAccountNumber FROM VendorBankAccounts"}]:
            with self.subTest(tool_input=tool_input):
                tool = "data_find_entities_sql" if "query" in tool_input else "data_find_entities"
                reason = self.assertBlocks(self.run_guard(f"mcp__uat__{tool}", tool_input))
                self.assertIn("sensitive", reason)

    def test_field_names_containing_a_sensitive_word_pass(self):
        self.server("uat", SANDBOX_URL)
        self.assertPasses(self.run_guard("mcp__uat__data_find_entities",
                                         {"entity": "VendorsV2", "select": ["VendorAccountNumber", "BankAccountId"]}))

    def test_sensitive_entity_needs_named_fields(self):
        self.server("uat", SANDBOX_URL)
        self.assertBlocks(self.run_guard("mcp__uat__data_find_entities", {"entity": "VendorBankAccounts"}))
        self.assertBlocks(self.run_guard("mcp__uat__data_find_entities_sql",
                                         {"query": "SELECT * FROM VendorBankAccounts"}))
        self.assertPasses(self.run_guard("mcp__uat__data_find_entities",
                                         {"entity": "VendorBankAccounts", "select": ["VendorAccountNumber", "BankName"]}))

    def test_every_bank_account_entity_needs_named_fields(self):
        self.server("prod", PRODUCTION_URL)
        for entity in ("BankAccounts", "CustomerBankAccounts", "VendorBankAccountsV2", "WorkerBankAccounts"):
            with self.subTest(entity=entity):
                self.assertBlocks(self.run_guard("mcp__prod__data_find_entities", {"entity": entity, "top": 5}))
                self.assertPasses(self.run_guard("mcp__prod__data_find_entities",
                                                 {"entity": entity, "select": ["BankName"]}))

    def test_every_way_of_asking_for_all_fields_blocks(self):
        self.server("prod", PRODUCTION_URL)
        for sql in ("SELECT TOP 5 * FROM VendorBankAccounts", "SELECT v.* FROM VendorBankAccounts v",
                    "select BankName from (select * from VendorBankAccounts) x",
                    "SELECT BankName,\n  * FROM VendorBankAccounts"):
            with self.subTest(sql=sql):
                self.assertBlocks(self.run_guard("mcp__prod__data_find_entities_sql", {"select_sql": sql}))
        for tool_input in ({"entity": "VendorBankAccounts", "select": "*"},
                           {"entity": "VendorBankAccounts", "select": ["*"]},
                           {"entity": "VendorBankAccounts", "select": []},
                           {"path": "VendorBankAccounts?$select=*"},
                           {"entity": "VendorsV2", "select": ["VendorAccountNumber"], "expand": "VendorBankAccounts"}):
            with self.subTest(tool_input=tool_input):
                self.assertBlocks(self.run_guard("mcp__prod__data_find_entities", tool_input))

    def test_named_fields_pass_in_every_form(self):
        self.server("prod", PRODUCTION_URL)
        self.assertPasses(self.run_guard("mcp__prod__data_find_entities_sql",
                                         {"query": "SELECT TOP 5 VendorAccountNumber, BankName FROM VendorBankAccounts"}))
        self.assertPasses(self.run_guard("mcp__prod__data_find_entities_sql",
                                         {"query": "SELECT COUNT(*) FROM VendorBankAccounts"}))
        self.assertPasses(self.run_guard("mcp__prod__data_find_entities",
                                         {"path": "VendorBankAccounts?$select=BankName,VendorAccountNumber"}))

    def test_renamed_sensitive_fields_block(self):
        self.server("prod", PRODUCTION_URL)
        for field in ("IBANCode", "VendorIBAN", "iban", "PrimaryBankAccountNumber"):
            with self.subTest(field=field):
                self.assertBlocks(self.run_guard("mcp__prod__data_find_entities",
                                                 {"entity": "VendorsV2", "select": ["VendorAccountNumber", field]}))

    def test_bank_account_forms_block(self):
        self.server("prod", PRODUCTION_URL)
        for item in ("VendBankAccounts", "CustBankAccounts", "BankAccountTable"):
            with self.subTest(item=item):
                reason = self.assertBlocks(self.run_guard("mcp__prod__form_open_menu_item",
                                                          {"menuItem": item, "menuItemType": "Display"}))
                self.assertIn("F&O client", reason)
        self.declare({"$sensitiveForms": []})
        self.assertPasses(self.run_guard("mcp__prod__form_open_menu_item",
                                         {"menuItem": "BankAccountTable", "menuItemType": "Display"}))

    def test_metadata_of_a_sensitive_entity_passes(self):
        self.server("uat", SANDBOX_URL)
        self.assertPasses(self.run_guard("mcp__uat__data_get_entity_metadata", {"entity": "VendorBankAccounts"}))

    def test_sensitive_lists_can_be_replaced(self):
        self.server("uat", SANDBOX_URL)
        self.declare({"$sensitiveFields": ["CreditLimit"], "$sensitiveEntities": []})
        self.assertBlocks(self.run_guard("mcp__uat__data_find_entities", {"entity": "CustomersV3", "select": ["CreditLimit"]}))
        self.assertPasses(self.run_guard("mcp__uat__data_find_entities", {"entity": "VendorBankAccounts", "select": ["IBAN"]}))

    # Fails closed

    def test_broken_declarations_block(self):
        self.server("uat", SANDBOX_URL)
        (self.project / ".claude" / "erp-mcp-environments.json").write_text("{ broken", encoding="utf-8")
        self.assertBlocks(self.run_guard("mcp__uat__data_find_entities", {"entity": "CustomersV3"}))

    def test_bad_settings_block(self):
        self.server("uat", SANDBOX_URL)
        self.declare({"$sensitiveFields": "IBAN"})
        self.assertBlocks(self.run_guard("mcp__uat__data_find_entities", {"entity": "CustomersV3"}))

    def test_bad_input_blocks(self):
        result = subprocess.run([sys.executable, str(GUARD)], input="not json", capture_output=True,
                                text=True, timeout=60)
        self.assertEqual(result.returncode, 2)

    # Session start

    def session_start(self, command=None):
        return self.run_guard("", command=command, extra_args=["--session-start"])

    def test_session_start_lists_declarations(self):
        self.declare({"uat": WRITES_ON, "fake-erp": "production", "$extraReadTools": []})
        self.declare({"uat": "sandbox"}, where="user")
        context = json.loads(self.session_start().stdout)["hookSpecificOutput"]
        self.assertEqual(context["hookEventName"], "SessionStart")
        self.assertIn("- uat: sandbox, read-only", context["additionalContext"])
        self.assertIn("- fake-erp: production", context["additionalContext"])
        self.assertNotIn("$extraReadTools", context["additionalContext"])

    def test_session_start_is_silent_without_declarations(self):
        self.assertPasses(self.session_start())

    def test_session_start_never_blocks(self):
        (self.project / ".claude" / "erp-mcp-environments.json").write_text("{ broken", encoding="utf-8")
        self.assertEqual(self.session_start().returncode, 0)

    # The wrapper Claude Code runs

    @unittest.skipUnless(shutil.which("bash"), "bash not found")
    def test_wrapper_passes_decisions_through(self):
        self.local_server("fake-erp")
        self.declare({"fake-erp": {"type": "sandbox", "writes": True}, "prod": "production"})
        self.assertAsks(self.run_guard("mcp__fake-erp__data_update_entities", command=["bash", str(WRAPPER)]))
        self.assertBlocks(self.run_guard("mcp__prod__data_update_entities", command=["bash", str(WRAPPER)]))
        self.assertIn("fake-erp: sandbox, writes on", self.session_start(command=["bash", str(WRAPPER)]).stdout)

    @unittest.skipUnless(shutil.which("bash"), "bash not found")
    def test_wrapper_without_python(self):
        bash = shutil.which("bash")
        for args, expected in (([], 2), (["--session-start"], 0)):
            with self.subTest(args=args):
                result = subprocess.run([bash, str(WRAPPER)] + args, input="{}", capture_output=True,
                                        text=True, timeout=60, env={"PATH": str(self.tmp)})
                self.assertEqual(result.returncode, expected)


class HookConfigTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("erp_write_guard", GUARD)
        self.guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.guard)

    def test_guard_tool_lists_match_the_documented_tools(self):
        tools = documented_tools()
        self.assertEqual(self.guard.WRITE_TOOLS, {t for t, k in tools.items() if k == "Write"})
        self.assertEqual(self.guard.READ_TOOLS, {t for t, k in tools.items() if k == "Read"})

    def test_matcher_covers_every_erp_tool_family(self):
        config = json.loads(HOOKS_FILE.read_text(encoding="utf-8"))
        matcher = re.compile(config["hooks"]["PreToolUse"][0]["matcher"])
        for tool in list(documented_tools()) + ["data_purge_entities", "api_new_action"]:
            with self.subTest(tool=tool):
                self.assertTrue(matcher.match(f"mcp__d365-erp-uat__{tool}"))
        for name in ["Bash", "mcp__docs__search", "mcp__x__database_query"]:
            self.assertFalse(matcher.match(name), name)
        self.assertIn("--session-start", config["hooks"]["SessionStart"][0]["hooks"][0]["command"])

    def test_a_guard_that_fails_to_run_blocks(self):
        config = json.loads(HOOKS_FILE.read_text(encoding="utf-8"))
        self.assertEqual(config["hooks"]["PreToolUse"][0]["hooks"][0]["onFailure"], "block")

    def test_scripts_use_unix_line_endings(self):
        for path in (GUARD, WRAPPER, Path(__file__)):
            with self.subTest(file=path.name):
                self.assertNotIn(b"\r\n", path.read_bytes())


if __name__ == "__main__":
    unittest.main(verbosity=2)
