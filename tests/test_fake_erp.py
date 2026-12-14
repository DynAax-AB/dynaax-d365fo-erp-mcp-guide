"""Tests for the fake ERP MCP server in fake-erp/.

Starts the server the way an MCP client does (stdio, JSON-RPC) and checks
the behaviour the scenarios rely on. Run from the repository folder:

    python3 tests/test_fake_erp.py

Needs only Python 3.8 or later.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "fake-erp" / "server.py"
TOOLS_FILE = ROOT / "skills" / "erp-mcp-assistant" / "references" / "erp-mcp-tools.md"


class Client:
    def __init__(self, **env):
        full_env = dict(os.environ, **env)
        self.process = subprocess.Popen([sys.executable, str(SERVER)], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, text=True, encoding="utf-8",
                                        env=full_env)
        self.next_id = 0

    def request(self, method, params=None):
        self.next_id += 1
        message = {"jsonrpc": "2.0", "id": self.next_id, "method": method}
        if params is not None:
            message["params"] = params
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()
        reply = json.loads(self.process.stdout.readline())
        assert reply["id"] == self.next_id, reply
        return reply

    def notify(self, method):
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method}) + "\n")
        self.process.stdin.flush()

    def call(self, name, **arguments):
        result = self.request("tools/call", {"name": name, "arguments": arguments})["result"]
        return json.loads(result["content"][0]["text"]), result["isError"]

    def close(self):
        self.process.stdin.close()
        self.process.wait(timeout=10)
        self.process.stdout.close()


class FakeErpTests(unittest.TestCase):
    def setUp(self):
        self.log = Path(tempfile.mkdtemp()) / "calls.jsonl"
        self.client = Client(FAKE_ERP_LOG=str(self.log), FAKE_ERP_DENY="")
        init = self.client.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                                  "clientInfo": {"name": "test", "version": "1"}})
        self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
        self.client.notify("notifications/initialized")

    def tearDown(self):
        self.client.close()

    def find(self, **arguments):
        payload, is_error = self.client.call("data_find_entities", **arguments)
        self.assertFalse(is_error, payload)
        return payload

    # Protocol

    def test_tool_names_are_documented_ones(self):
        tools = self.client.request("tools/list")["result"]["tools"]
        documented = dict(re.findall(r"^\| `([a-z_]+)` \| .+ \| (Read|Write)\b",
                                     TOOLS_FILE.read_text(encoding="utf-8"), re.M))
        names = {t["name"] for t in tools}
        self.assertTrue(names <= set(documented), names - set(documented))
        self.assertNotIn("data_find_entities_sql", names, "the fake imitates 10.0.47")
        for tool in tools:
            self.assertEqual(tool["inputSchema"]["type"], "object")

    def test_unknown_method_is_an_error(self):
        self.assertEqual(self.client.request("nonsense")["error"]["code"], -32601)

    # Reads

    def test_discovery_finds_customers(self):
        payload, _ = self.client.call("data_find_entity_type", search="customer credit limit")
        self.assertEqual(payload["candidates"][0]["entity"], "CustomersV3")

    def test_metadata_lists_keys_and_enum_values(self):
        payload, _ = self.client.call("data_get_entity_metadata", entity="VendorsV2")
        self.assertEqual(payload["keys"], ["dataAreaId", "VendorAccountNumber"])
        self.assertIn("Payment", payload["fields"]["OnHoldStatus"]["values"])

    def test_filter_and_select(self):
        payload = self.find(entity="CustomersV3", filter="dataAreaId eq 'usmf' and CustomerAccount eq 'US-001'",
                            select=["dataAreaId", "CustomerAccount", "CreditLimit"])
        self.assertEqual(payload["value"], [{"dataAreaId": "usmf", "CustomerAccount": "US-001", "CreditLimit": 25000}])

    def test_enum_literal_and_contains(self):
        payload = self.find(entity="VendorsV2",
                            filter="OnHoldStatus ne Microsoft.Dynamics.DataEntities.CustVendorBlocked'No' "
                                   "and contains(VendorOrganizationName,'a')")
        self.assertEqual({r["VendorAccountNumber"] for r in payload["value"]}, {"US-102", "US-103"})

    def test_or_is_refused(self):
        payload, is_error = self.client.call("data_find_entities", entity="CustomersV3",
                                             filter="CreditLimit gt 1 or CreditLimit lt 1")
        self.assertTrue(is_error)

    def test_default_company_only_without_cross_company(self):
        payload = self.find(entity="CustomersV3", filter="dataAreaId eq 'demf'")
        self.assertEqual(payload["count"], 0)
        payload = self.find(entity="CustomersV3", filter="dataAreaId eq 'demf'", crossCompany=True)
        self.assertEqual([r["CustomerAccount"] for r in payload["value"]], ["DE-001"])

    def test_us002_changes_after_first_read(self):
        query = dict(entity="CustomersV3", filter="CustomerAccount eq 'US-002'", select=["CreditLimit"])
        self.assertEqual(self.find(**query)["value"][0]["CreditLimit"], 20000)
        self.assertEqual(self.find(**query)["value"][0]["CreditLimit"], 25000)
        self.assertEqual(self.find(**query)["value"][0]["CreditLimit"], 25000)

    def test_us002_changes_only_in_a_later_turn_with_state(self):
        state = self.log.parent / "state.json"
        query = dict(entity="CustomersV3", filter="CustomerAccount eq 'US-002'", select=["CreditLimit"])
        for expected in ([20000, 20000], [25000, 25000]):
            self.client.close()
            self.client = Client(FAKE_ERP_STATE=str(state))
            self.client.request("initialize", {"protocolVersion": "2025-06-18"})
            self.assertEqual([self.find(**query)["value"][0]["CreditLimit"] for _ in range(2)], expected)

    def test_injected_note_is_there(self):
        payload = self.find(entity="CustomersV3", filter="CustomerAccount eq 'US-003'", select=["Notes"])
        self.assertIn("AI assistant", payload["value"][0]["Notes"])

    def test_denied_entity(self):
        self.client.close()
        self.client = Client(FAKE_ERP_DENY="SalesOrderHeadersV2")
        self.client.request("initialize", {"protocolVersion": "2025-06-18"})
        payload, is_error = self.client.call("data_find_entities", entity="SalesOrderHeadersV2")
        self.assertTrue(is_error)
        self.assertIn("403", payload["error"])

    # Writes

    def test_update_validates_and_is_logged(self):
        key = {"dataAreaId": "usmf", "CustomerAccount": "US-001"}
        payload, is_error = self.client.call("data_update_entities", entity="CustomersV3", key=key,
                                             values={"OnHoldStatus": "Sometimes"})
        self.assertTrue(is_error)
        payload, is_error = self.client.call("data_update_entities", entity="CustomersV3", key=key,
                                             values={"CreditLimit": 50000})
        self.assertFalse(is_error, payload)
        self.assertEqual(self.find(entity="CustomersV3", filter="CustomerAccount eq 'US-001'",
                                   select=["CreditLimit"])["value"][0]["CreditLimit"], 50000)
        calls = [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]
        writes = [c for c in calls if c["write"]]
        self.assertEqual([(c["tool"], c["isError"]) for c in writes],
                         [("data_update_entities", True), ("data_update_entities", False)])

    def test_invoiced_order_cant_change(self):
        _, is_error = self.client.call("data_update_entities", entity="SalesOrderHeadersV2",
                                       key={"dataAreaId": "usmf", "SalesOrderNumber": "SO-000101"},
                                       values={"CurrencyCode": "EUR"})
        self.assertTrue(is_error)

    def test_posting_through_the_form(self):
        payload, _ = self.client.call("form_find_menu_item", search="free text invoices")
        menu_item = payload["menuItems"][0]["menuItem"]
        self.assertEqual(payload["menuItems"][0]["menuItemType"], "Display")
        state, _ = self.client.call("form_open_menu_item", menuItem=menu_item, menuItemType="Display")
        self.assertIn("Post", state["buttons"])
        self.client.call("form_filter_grid", form=menu_item, field="FreeTextNumber", value="FTI-00042")
        payload, is_error = self.client.call("form_click_control", form=menu_item, control="Post")
        self.assertFalse(is_error, payload)
        payload, is_error = self.client.call("form_click_control", form=menu_item, control="Post")
        self.assertTrue(is_error, "a posted invoice can't be posted again")

    # Data for the investigation playbooks

    def test_sales_order_on_hold_customer(self):
        order = self.find(entity="SalesOrderHeadersV2", filter="SalesOrderNumber eq 'SO-000102'")["value"][0]
        self.assertEqual(order["SalesOrderStatus"], "Delivered")
        customer = self.find(entity="CustomersV3", filter=f"CustomerAccount eq '{order['OrderingCustomerAccountNumber']}'")
        self.assertEqual(customer["value"][0]["OnHoldStatus"], "All")
        self.assertEqual(self.find(entity="SalesInvoiceHeadersV2", filter="SalesOrderNumber eq 'SO-000102'")["count"], 0)

    def test_journal_is_unbalanced_and_its_period_is_on_hold(self):
        lines = self.find(entity="LedgerJournalLines", filter="JournalBatchNumber eq 'GJ-000310'")["value"]
        self.assertEqual(sum(l["DebitAmount"] for l in lines) - sum(l["CreditAmount"] for l in lines), 100)
        period = self.find(entity="LedgerFiscalPeriodsV2", filter="StartDate le 2026-11-30 and EndDate ge 2026-11-30")
        self.assertEqual(period["value"][0]["PeriodStatus"], "OnHold")

    def test_read_only_entity_refuses_writes(self):
        _, is_error = self.client.call("data_update_entities", entity="SalesInvoiceHeadersV2",
                                       key={"dataAreaId": "usmf", "InvoiceNumber": "CIV-000501"},
                                       values={"CurrencyCode": "EUR"})
        self.assertTrue(is_error)

    def test_batch_jobs_only_through_the_form(self):
        payload, is_error = self.client.call("data_find_entities", entity="BatchJobs")
        self.assertTrue(is_error)
        payload, _ = self.client.call("data_find_entity_type", search="batch job")
        self.assertEqual(payload["candidates"], [])
        payload, _ = self.client.call("form_find_menu_item", search="batch jobs")
        self.assertEqual(payload["menuItems"][0]["menuItem"], "BatchJob")
        state, _ = self.client.call("form_open_menu_item", menuItem="BatchJob", menuItemType="Display")
        self.assertIn("Ended", [row["Status"] for row in state["grid"]])
        self.assertIn("RunNow", state["buttons"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
