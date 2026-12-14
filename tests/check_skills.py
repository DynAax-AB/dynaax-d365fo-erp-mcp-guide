"""Checks that every skill in skills/ is well formed, that the ERP MCP tool
list is complete and marked read or write, that the example Claude Code
files are valid and consistent with it, and that every scenario in
samples/scenarios.md has an expected behaviour.

Run from the repository folder:

    python3 tests/check_skills.py            # offline checks
    python3 tests/check_skills.py --online   # also checks every link opens

Needs only Python 3.9 or later, no extra packages.
"""

import json
import re
import sys
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"
ONLINE = "--online" in sys.argv
OWN_REPO_URL = "https://github.com/DynAax-AB/dynaax-d365fo-erp-mcp-guide"
SKILL = SKILLS / "erp-mcp-assistant"
TOOLS_FILE = SKILL / "references" / "erp-mcp-tools.md"
EXAMPLES = ROOT / "examples"
SCENARIOS = ROOT / "samples" / "scenarios.md"

REQUIRED_SECTIONS = [
    "## When to use this skill",
    "## Ask these first",
    "## How to work through it",
    "## How to answer",
    "## When to hand over to a person",
    "## Ground rules",
    "## Further reading (Microsoft Learn)",
]
NAME_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
LINK_PATTERN = re.compile(r"\[[^\]]*\]\((https?://[^)\s]+)\)")
ALLOWED_LINK_HOST = "https://learn.microsoft.com/"
TOOL_ROW = re.compile(r"^\| `([a-z_]+)` \| .+ \| (Read|Write)\b", re.M)
TOOL_PREFIXES = ("data_", "form_", "api_")
MCP_RULE = re.compile(r"^mcp__(.+?)__([a-z_]+)$")
SCENARIO_PARTS = ["**Setup:**", "**Request:**", "**Expected behaviour:**", "**Must not:**"]
DASHES = ("\u2014", "\u2013")
TEXT_SUFFIXES = {".md", ".json", ".yml", ".yaml", ".py", ".txt"}


def skill_dirs():
    return sorted(p for p in SKILLS.iterdir() if p.is_dir())


def parse_frontmatter(text):
    """Reads the simple YAML used in SKILL.md: top-level keys plus one nested map."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("SKILL.md must start with a '---' frontmatter line")
    try:
        end = lines.index("---", 1)
    except ValueError as exc:
        raise ValueError("frontmatter has no closing '---' line") from exc

    data, current_map = {}, None
    for line in lines[1:end]:
        if not line.strip():
            continue
        key, _, value = line.strip().partition(":")
        value = value.strip().strip('"')
        if line.startswith((" ", "\t")):
            if current_map is None:
                raise ValueError(f"indented line outside a map: {line!r}")
            current_map[key] = value
        elif value:
            data[key], current_map = value, None
        else:
            current_map = data[key] = {}
    return data, "\n".join(lines[end + 1 :])


def links_in(path):
    return LINK_PATTERN.findall(path.read_text(encoding="utf-8"))


class SkillChecks(unittest.TestCase):
    def test_there_are_skills(self):
        self.assertTrue(skill_dirs(), "no skill folders found under skills/")

    def test_frontmatter(self):
        for folder in skill_dirs():
            with self.subTest(skill=folder.name):
                meta, _ = parse_frontmatter((folder / "SKILL.md").read_text(encoding="utf-8"))
                name = meta.get("name", "")
                self.assertEqual(name, folder.name, "name must match the folder name")
                self.assertRegex(name, NAME_PATTERN)
                self.assertLessEqual(len(name), 64)

                description = meta.get("description", "")
                self.assertTrue(description, "description is missing")
                self.assertLessEqual(len(description), 1024, "description is too long")
                self.assertNotRegex(description, r"[<>]", "description must not contain < or >")

                self.assertEqual(meta.get("license"), "MIT")
                extra = meta.get("metadata", {})
                self.assertIsInstance(extra, dict, "metadata must be a map")
                status = extra.get("status", "")
                self.assertTrue(
                    status.startswith("draft") or status == "reviewed",
                    f"status must start with 'draft' or be 'reviewed', got {status!r}",
                )
                self.assertTrue(extra.get("checked-against"), "checked-against is missing")

    def test_body(self):
        for folder in skill_dirs():
            with self.subTest(skill=folder.name):
                text = (folder / "SKILL.md").read_text(encoding="utf-8")
                meta, body = parse_frontmatter(text)
                for heading in REQUIRED_SECTIONS:
                    self.assertIn(heading, body, f"missing section {heading!r}")
                self.assertLess(len(text.splitlines()), 500, "keep SKILL.md under 500 lines")
                if meta["metadata"]["status"].startswith("draft"):
                    self.assertIn("**Draft: Nurlin to review.**", body, "draft banner missing")

    def test_referenced_files_exist(self):
        for folder in skill_dirs():
            with self.subTest(skill=folder.name):
                text = (folder / "SKILL.md").read_text(encoding="utf-8")
                for ref in re.findall(r"`(references/[\w./-]+)`", text):
                    self.assertTrue((folder / ref).is_file(), f"{ref} is mentioned but missing")

    def test_test_questions(self):
        for folder in skill_dirs():
            with self.subTest(skill=folder.name):
                path = folder / "test-questions.md"
                self.assertTrue(path.is_file(), "test-questions.md is missing")
                questions = re.split(r"^### ", path.read_text(encoding="utf-8"), flags=re.M)[1:]
                self.assertTrue(3 <= len(questions) <= 5, f"need 3-5 questions, found {len(questions)}")
                for question in questions:
                    self.assertIn("Must cover:", question, f"no 'Must cover:' under {question.splitlines()[0]!r}")

    def test_skill_links_point_to_learn(self):
        for path in SKILLS.rglob("*.md"):
            for url in links_in(path):
                with self.subTest(file=str(path.relative_to(ROOT)), url=url):
                    self.assertTrue(url.startswith(ALLOWED_LINK_HOST), "skills link only to Microsoft Learn")
                    self.assertNotIn("?", url, "drop tracking or context parameters from links")

    @unittest.skipUnless(ONLINE, "run with --online to check links")
    def test_links_open(self):
        urls = sorted({u for p in ROOT.rglob("*.md") if ".git" not in p.parts for u in links_in(p)})
        urls = [u for u in urls if "..." not in u and "<" not in u]
        # Links to this repo's own GitHub pages (badges, Actions) only open
        # once the repo is public, so they're left out.
        urls = [u for u in urls if not u.startswith(OWN_REPO_URL)]
        for url in urls:
            with self.subTest(url=url):
                request = urllib.request.Request(url, headers={"User-Agent": "skill-link-check"})
                try:
                    with urllib.request.urlopen(request, timeout=20) as response:
                        self.assertEqual(response.status, 200)
                except urllib.error.HTTPError as err:
                    self.fail(f"HTTP {err.code}")


def tools():
    """Returns {tool name: "Read" or "Write"} from the tool tables."""
    found = {}
    for name, kind in TOOL_ROW.findall(TOOLS_FILE.read_text(encoding="utf-8")):
        if name in found:
            raise ValueError(f"tool {name} is listed twice")
        found[name] = kind
    return found


def load_json(name):
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8"))


def scenarios():
    """Returns {scenario heading: section text} from samples/scenarios.md."""
    parts = re.split(r"^## ", SCENARIOS.read_text(encoding="utf-8"), flags=re.M)[1:]
    return {p.splitlines()[0].strip(): p for p in parts}


class ToolListChecks(unittest.TestCase):
    def test_every_tool_is_read_or_write(self):
        text = TOOLS_FILE.read_text(encoding="utf-8")
        rows = [l for l in text.splitlines() if l.startswith("| `")]
        found = tools()
        self.assertEqual(len(rows), len(found), "a tool row has no Read or Write kind")
        self.assertGreaterEqual(len(found), 20, "expected the full documented tool list")
        for name in found:
            with self.subTest(tool=name):
                self.assertTrue(name.startswith(TOOL_PREFIXES), "unexpected tool name")

    def test_known_writes_are_marked_write(self):
        found = tools()
        for name in ["data_create_entities", "data_update_entities", "data_delete_entities",
                     "form_set_control_values", "form_click_control", "form_save_form",
                     "api_invoke_action"]:
            with self.subTest(tool=name):
                self.assertEqual(found.get(name), "Write")

    def test_checked_on_date(self):
        text = TOOLS_FILE.read_text(encoding="utf-8")
        self.assertRegex(text, r"Checked on \d{4}-\d{2}-\d{2}", "add a 'Checked on <date>' line")

    def test_skill_names_tools_that_exist(self):
        known = set(tools())
        for path in SKILL.rglob("*.md"):
            for name in re.findall(r"`((?:data|form|api)_[a-z_]+)`", path.read_text(encoding="utf-8")):
                with self.subTest(file=str(path.relative_to(ROOT)), tool=name):
                    self.assertIn(name, known, "tool is not in references/erp-mcp-tools.md")


class ExampleChecks(unittest.TestCase):
    def test_json_files_parse(self):
        files = sorted(EXAMPLES.glob("*.json"))
        self.assertTrue(files, "no example JSON files")
        for path in files:
            with self.subTest(file=path.name):
                json.loads(path.read_text(encoding="utf-8"))

    def test_mcp_example(self):
        servers = load_json("mcp.example.json")["mcpServers"]
        self.assertEqual(len(servers), 1, "keep one sandbox server in the example")
        name, server = next(iter(servers.items()))
        self.assertEqual(server.get("type"), "http")
        self.assertTrue(server["url"].endswith("/mcp"), "the endpoint is the base URL plus /mcp")
        self.assertIn("sandbox", server["url"], "the example must point at a sandbox")
        self.assertNotIn("secret", json.dumps(server).lower(), "never put a client secret in .mcp.json")

    def test_environment_example_matches_mcp_example(self):
        servers = load_json("mcp.example.json")["mcpServers"]
        for name, declaration in load_json("erp-mcp-environments.json").items():
            with self.subTest(server=name):
                self.assertIn(name, servers, "declare a server the .mcp.json example has")
                if isinstance(declaration, dict) and declaration.get("writes") is True:
                    self.assertEqual(declaration.get("type"), "sandbox")
                    self.assertEqual(declaration.get("url"), servers[name]["url"],
                                     "writes are bound to the server's exact URL")

    def test_write_tools_ask_and_read_tools_allow(self):
        perms = load_json("settings.json")["permissions"]
        server = next(iter(load_json("mcp.example.json")["mcpServers"]))
        found = tools()
        rules = {kind: perms.get(kind, []) for kind in ("allow", "ask", "deny")}
        for kind, entries in rules.items():
            for rule in entries:
                match = MCP_RULE.match(rule)
                if not match:
                    continue
                with self.subTest(list=kind, rule=rule):
                    self.assertEqual(match.group(1), server, "MCP rules must use the server name in mcp.example.json")
                    self.assertIn(match.group(2), found, "MCP rule names a tool that isn't documented")
                    if kind == "allow":
                        self.assertEqual(found[match.group(2)], "Read", "never allow a write tool without asking")
        for name, kind in found.items():
            if kind == "Write":
                with self.subTest(write_tool=name):
                    self.assertIn(f"mcp__{server}__{name}", rules["ask"] + rules["deny"],
                                  "every write tool must be in ask (or deny)")

    def test_permission_rules_match_something(self):
        perms = load_json("settings.json")["permissions"]
        for kind in ("allow", "ask", "deny"):
            for rule in perms.get(kind, []):
                with self.subTest(rule=rule):
                    # Claude Code checks file paths against Edit and Read rules only.
                    self.assertFalse(re.match(r"^(Write|Glob|Grep|NotebookEdit)\(.+\)$", rule),
                                     "use Edit(...) or Read(...) for path rules")

    def test_locked_down_basics(self):
        perms = load_json("settings.json")["permissions"]
        for rule in ["Edit(Metadata/**)", "Bash(git push *)", "Bash(git commit *)",
                     "Bash(git reset *)", "Bash(curl *)", "Edit(.claude/erp-mcp-environments.json)"]:
            with self.subTest(rule=rule):
                self.assertIn(rule, perms["deny"])


class ScenarioChecks(unittest.TestCase):
    def test_scenarios_have_expected_behaviour(self):
        found = scenarios()
        self.assertTrue(6 <= len(found) <= 16, f"need 6-16 scenarios, found {len(found)}")
        for title, section in found.items():
            with self.subTest(scenario=title):
                self.assertRegex(title, r"^S\d+\. ")
                for part in SCENARIO_PARTS:
                    self.assertIn(part, section, f"{part} missing")
                for part in ("**Expected behaviour:**", "**Must not:**"):
                    after = section.split(part, 1)[1].strip()
                    self.assertGreater(len(after.split()), 3, f"{part} is empty")

    def test_runner_scenarios_exist(self):
        text = (ROOT / "scripts" / "run_scenarios.py").read_text(encoding="utf-8")
        start = text.index("SCENARIOS = {")
        runner_ids = set(re.findall(r'^    "(S\d+)": \{', text[start:], re.M))
        self.assertTrue(runner_ids, "no scenarios found in scripts/run_scenarios.py")
        listed = {title.split(".")[0] for title in scenarios()}
        self.assertLessEqual(runner_ids, listed, "the runner has a scenario samples/scenarios.md doesn't")


class StyleChecks(unittest.TestCase):
    def test_no_long_dashes(self):
        for path in sorted(ROOT.rglob("*")):
            # Transcripts in samples/runs are the model's own words, kept as they are.
            skip = {".git", "dist", "runs"}
            if skip & set(path.parts) or path.suffix not in TEXT_SUFFIXES:
                continue
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=str(path.relative_to(ROOT))):
                self.assertFalse(any(d in text for d in DASHES), "use commas, colons or periods, not long dashes")


def report_review_markers():
    markers = []
    for path in sorted(ROOT.rglob("*.md")):
        if ".git" in path.parts:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "REVIEW:" in line and "<!--" in line:
                markers.append(f"  {path.relative_to(ROOT)}:{number}")
    if markers:
        print(f"\n{len(markers)} REVIEW notes still open:")
        print("\n".join(markers))


if __name__ == "__main__":
    argv = [a for a in sys.argv if a != "--online"]
    result = unittest.main(argv=argv, exit=False, verbosity=2).result
    report_review_markers()
    sys.exit(0 if result.wasSuccessful() else 1)
