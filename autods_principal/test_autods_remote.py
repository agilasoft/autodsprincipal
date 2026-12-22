# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import ast
import unittest
from pathlib import Path

from autods_principal.autods_remote import parse_row_list, redact_secrets, require_https_url
from autods_principal.rules import PrincipalError

ROOT = Path(__file__).resolve().parent


class TestAutoDSRemote(unittest.TestCase):
	def test_https_helper_does_not_import_frappe(self):
		source = (ROOT / "autods_remote.py").read_text(encoding="utf-8")
		tree = ast.parse(source)
		imported = []
		for node in ast.walk(tree):
			if isinstance(node, ast.Import):
				imported.extend(alias.name.split(".")[0] for alias in node.names)
			elif isinstance(node, ast.ImportFrom) and node.module:
				imported.append(node.module.split(".")[0])
		self.assertNotIn("frappe", imported)

	def test_https_url_has_no_path_query_or_credentials(self):
		self.assertEqual(require_https_url("https://dealer.example"), "https://dealer.example")
		self.assertEqual(require_https_url("https://dealer.example/"), "https://dealer.example")
		for bad in (
			"http://dealer.example",
			"https://dealer.example/app",
			"https://dealer.example?x=1",
			"https://user:secret@dealer.example",
		):
			with self.assertRaises(PrincipalError):
				require_https_url(bad)

	def test_row_lists_accept_json_strings(self):
		self.assertEqual(parse_row_list('[{"name": "VDN-1"}]', "Deliveries"), [{"name": "VDN-1"}])
		self.assertEqual(parse_row_list([{"name": "WC-1"}], "Claims"), [{"name": "WC-1"}])
		self.assertEqual(parse_row_list(None, "Claims"), [])

	def test_secrets_are_redacted(self):
		self.assertEqual(
			redact_secrets("token abc:xyz failed", ("abc", "xyz")),
			"token [redacted]:[redacted] failed",
		)


if __name__ == "__main__":
	unittest.main()
