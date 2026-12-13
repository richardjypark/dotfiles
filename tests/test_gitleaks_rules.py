#!/usr/bin/env python3
"""The repository gitleaks config keeps the default rules and its custom rules match their samples."""

import importlib.util
from pathlib import Path
import re
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/check-gitleaks-rules.py"
SPEC = importlib.util.spec_from_file_location("gitleaks_rules", SCRIPT)
rules_check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(rules_check)
CONFIG = tomllib.loads((ROOT / ".gitleaks.toml").read_text())
CUSTOM = {rule["id"]: rule for rule in CONFIG["rules"]}


def custom_hits(text):
    hits = set()
    for rule_id, rule in CUSTOM.items():
        for match in re.finditer(rule["regex"], text):
            secret = match.group(rule.get("secretGroup", 0))
            allowed = False
            for allowlist in rule.get("allowlists", []):
                target = secret if allowlist.get("regexTarget", "secret") == "secret" else match.group(0)
                allowed = allowed or any(re.search(pattern, target) for pattern in allowlist["regexes"])
            if not allowed:
                hits.add(rule_id)
    return hits


class GitleaksRulesTest(unittest.TestCase):
    def test_config_extends_the_default_rules(self):
        self.assertIs(CONFIG["extend"]["useDefault"], True)
        self.assertNotIn("path", CONFIG["extend"])
        self.assertNotIn("disabledRules", CONFIG["extend"])

    def test_config_defines_exactly_the_checked_custom_rules(self):
        self.assertEqual(set(CUSTOM), set(rules_check.CUSTOM_RULES))
        for rule in CUSTOM.values():
            self.assertTrue(rule["keywords"], rule["id"])

    def test_each_custom_rule_finds_its_positive_samples(self):
        samples = [(rule, text) for rule, text in rules_check.positive_samples() if rule in CUSTOM]
        self.assertEqual({rule for rule, _ in samples}, set(CUSTOM))
        for number, (rule, text) in enumerate(samples, 1):
            with self.subTest(sample=number, rule=rule):
                self.assertIn(rule, custom_hits(text))

    def test_placeholders_do_not_match_a_custom_rule(self):
        for number, text in enumerate(rules_check.placeholder_samples(), 1):
            with self.subTest(sample=number):
                self.assertEqual(custom_hits(text), set())

    def test_samples_are_built_at_run_time(self):
        for path in (SCRIPT, Path(__file__), ROOT / ".gitleaks.toml"):
            with self.subTest(path=path.name):
                self.assertEqual(custom_hits(path.read_text()), set())

    def test_samples_are_stable(self):
        self.assertEqual(rules_check.positive_samples(), rules_check.positive_samples())
        self.assertEqual(rules_check.noise("seed", 12, rules_check.HEX), rules_check.noise("seed", 12, rules_check.HEX))


if __name__ == "__main__":
    unittest.main()
