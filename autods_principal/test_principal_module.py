# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent


class TestPrincipalModule(unittest.TestCase):
	def test_ping_and_receive_export_exist(self):
		source = (ROOT / "principal" / "integration.py").read_text(encoding="utf-8")
		self.assertIn("def ping(", source)
		self.assertIn("def receive_export(", source)
		self.assertIn('@frappe.whitelist()', source)
		self.assertIn('{"ok": 1, "app": "autods_principal"}', source)
		self.assertIn("Guest", source)

	def test_dealer_connection_stores_password_fields(self):
		payload = json.loads(
			(ROOT / "dealer_mgt" / "doctype" / "dealer_connection" / "dealer_connection.json").read_text(
				encoding="utf-8"
			)
		)
		fields = {field["fieldname"]: field["fieldtype"] for field in payload["fields"]}
		self.assertEqual(payload["module"], "Dealer Mgt")
		self.assertEqual(fields["api_key"], "Password")
		self.assertEqual(fields["api_secret"], "Password")
		self.assertEqual(fields["dealer"], "Link")
		self.assertEqual(fields["autods_url"], "Data")
		self.assertEqual(fields["enabled"], "Check")
		self.assertEqual(fields["last_connect_ok"], "Check")
		self.assertEqual(fields["last_connect_message"], "Small Text")

	def test_network_dealer_has_no_api_key(self):
		payload = json.loads(
			(ROOT / "dealer_mgt" / "doctype" / "network_dealer" / "network_dealer.json").read_text(
				encoding="utf-8"
			)
		)
		names = {field["fieldname"] for field in payload["fields"]}
		self.assertNotIn("api_key", names)
		self.assertNotIn("api_secret", names)

	def test_connect_pull_and_push_methods_exist(self):
		connection = (
			ROOT / "dealer_mgt" / "doctype" / "dealer_connection" / "dealer_connection.py"
		).read_text(encoding="utf-8")
		writeback = (ROOT / "dealer_mgt" / "writeback.py").read_text(encoding="utf-8")
		self.assertIn("def connect(", connection)
		self.assertIn("def pull_export(", connection)
		self.assertIn("def push_decision(", writeback)
		self.assertIn("def push_target(", writeback)

	def test_app_icon_is_the_autods_mark(self):
		logo = (ROOT / "public" / "images" / "autods-logo.png").read_bytes()
		favicon = (ROOT / "public" / "images" / "autods-favicon.png").read_bytes()
		self.assertEqual(logo, favicon)
		self.assertTrue(logo.startswith(b"\x89PNG\r\n\x1a\n"))
		hooks = (ROOT / "hooks.py").read_text(encoding="utf-8")
		self.assertIn('app_logo_url = "/assets/autods_principal/images/autods-logo.png"', hooks)
		self.assertIn('"logo": app_logo_url', hooks)
		self.assertIn('"favicon": "/assets/autods_principal/images/autods-favicon.png"', hooks)
		self.assertIn('"splash_image": app_logo_url', hooks)
		icon = json.loads((ROOT / "desktop_icon" / "autods_principal.json").read_text(encoding="utf-8"))
		self.assertEqual(icon["icon_type"], "App")
		self.assertEqual(icon["logo_url"], "/assets/autods_principal/images/autods-logo.png")

	def test_principal_module_is_dashboard_only(self):
		modules = (ROOT / "modules.txt").read_text(encoding="utf-8").splitlines()
		self.assertEqual(modules, ["Dealer Mgt", "Principal"])
		self.assertFalse((ROOT / "principal" / "doctype").exists())
		sidebar = json.loads(
			(ROOT / "principal" / "sidebar" / "principal" / "principal.json").read_text(encoding="utf-8")
		)
		links = {item.get("link_to") for item in sidebar["items"]}
		self.assertIn("Dealer Connection", links)
		self.assertIn("Claims Awaiting Decision", links)
		workspace = json.loads(
			(ROOT / "principal" / "workspace" / "principal" / "principal.json").read_text(encoding="utf-8")
		)
		cards = [row["label"] for row in workspace["links"] if row["type"] == "Card Break"]
		self.assertEqual(cards, ["Network", "Deliveries", "Warranty", "Intake"])
		icon = json.loads((ROOT / "desktop_icon" / "principal.json").read_text(encoding="utf-8"))
		self.assertEqual(icon["logo_url"], "/assets/autods_principal/images/autods-logo.png")


if __name__ == "__main__":
	unittest.main()
