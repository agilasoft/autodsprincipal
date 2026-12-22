# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent


class TestPrincipalModule(unittest.TestCase):
	def test_ping_and_receive_export_exist(self):
		source = (ROOT / "dealers" / "integration.py").read_text(encoding="utf-8")
		legacy = (ROOT / "principal" / "integration.py").read_text(encoding="utf-8")
		self.assertIn("from autods_principal.dealers.integration import ping, receive_export", legacy)
		self.assertIn("def ping(", source)
		self.assertIn("def receive_export(", source)
		self.assertIn('@frappe.whitelist()', source)
		self.assertIn('{"ok": 1, "app": "autods_principal"}', source)
		self.assertIn("Guest", source)

	def test_dealer_connection_stores_password_fields(self):
		payload = json.loads(
			(ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.json").read_text(
				encoding="utf-8"
			)
		)
		fields = {field["fieldname"]: field["fieldtype"] for field in payload["fields"]}
		self.assertEqual(payload["module"], "Dealers")
		self.assertEqual(fields["api_key"], "Password")
		self.assertEqual(fields["api_secret"], "Password")
		self.assertEqual(fields["dealer"], "Link")
		self.assertEqual(fields["autods_url"], "Data")
		self.assertEqual(fields["enabled"], "Check")
		self.assertEqual(fields["last_connect_ok"], "Check")
		self.assertEqual(fields["last_connect_message"], "Small Text")

	def test_network_dealer_stores_native_password_fields(self):
		payload = json.loads(
			(ROOT / "dealers" / "doctype" / "network_dealer" / "network_dealer.json").read_text(
				encoding="utf-8"
			)
		)
		fields = {field["fieldname"]: field["fieldtype"] for field in payload["fields"]}
		self.assertEqual(fields["api_key"], "Password")
		self.assertEqual(fields["api_secret"], "Password")
		self.assertEqual(fields["api_base_url"], "Data")
		self.assertIn("api_connection", fields)

	def test_connect_pull_and_push_methods_exist(self):
		connection = (
			ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.py"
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
		self.assertIn('app_title = "Dealers"', hooks)
		icon = json.loads((ROOT / "desktop_icon" / "autods_principal.json").read_text(encoding="utf-8"))
		self.assertEqual(icon["icon_type"], "App")
		self.assertEqual(icon["label"], "Dealers")
		self.assertEqual(icon["name"], "Dealers")
		self.assertEqual(icon["logo_url"], "/assets/autods_principal/images/autods-logo.png")

	def test_dealers_is_the_only_dealer_module(self):
		modules = (ROOT / "modules.txt").read_text(encoding="utf-8").splitlines()
		self.assertEqual(modules, ["Dealers", "OEM Setup"])
		self.assertTrue((ROOT / "dealers" / "doctype" / "network_dealer").exists())
		self.assertFalse((ROOT / "dealer_mgt" / "doctype").exists())
		self.assertFalse((ROOT / "principal" / "doctype").exists())
		sidebar = json.loads(
			(ROOT / "dealers" / "sidebar" / "dealers" / "dealers.json").read_text(encoding="utf-8")
		)
		self.assertEqual(sidebar["title"], "Dealers")
		self.assertEqual(sidebar["module"], "Dealers")
		self.assertEqual(sidebar["items"][0]["link_to"], "Dealers")
		links = {item.get("link_to") for item in sidebar["items"]}
		self.assertIn("Dealer Connection", links)
		self.assertIn("Claims Awaiting Decision", links)
		self.assertNotIn("Make", links)
		self.assertNotIn("Dealer Mgt Settings", links)
		self.assertEqual(
			[item["label"] for item in sidebar["items"] if item["type"] == "Section Break"],
			["Network", "Deliveries", "Warranty", "Intake"],
		)
		self.assertTrue(all(item.get("icon") for item in sidebar["items"]))
		self.assertFalse((ROOT / "dealer_mgt" / "sidebar").exists())
		self.assertFalse((ROOT / "desktop_icon" / "dealer_mgt.json").exists())
		workspace = json.loads(
			(ROOT / "dealers" / "workspace" / "dealers" / "dealers.json").read_text(encoding="utf-8")
		)
		self.assertEqual(workspace["title"], "Dealers")
		self.assertEqual(workspace["module"], "Dealers")
		self.assertIn("<b>Dealers</b>", workspace["content"])
		cards = [row["label"] for row in workspace["links"] if row["type"] == "Card Break"]
		self.assertEqual(cards, ["Network", "Deliveries", "Warranty", "Intake"])
		icon = json.loads((ROOT / "desktop_icon" / "dealers.json").read_text(encoding="utf-8"))
		self.assertEqual(icon["label"], "Dealers")
		self.assertEqual(icon["link_to"], "Dealers")
		self.assertEqual(icon["logo_url"], "/assets/autods_principal/images/autods-logo.png")
		self.assertFalse((ROOT / "desktop_icon" / "principal.json").exists())
		settings = json.loads(
			(
				ROOT
				/ "oem_setup"
				/ "doctype"
				/ "dealer_mgt_settings"
				/ "dealer_mgt_settings.json"
			).read_text(encoding="utf-8")
		)
		self.assertEqual(settings["name"], "Dealer Mgt Settings")
		self.assertEqual(settings["module"], "OEM Setup")
		self.assertFalse((ROOT / "oem_setup" / "doctype" / "principal_settings").exists())
		make = json.loads((ROOT / "oem_setup" / "doctype" / "make" / "make.json").read_text(encoding="utf-8"))
		self.assertEqual(make["module"], "OEM Setup")
		oem_sidebar = json.loads(
			(ROOT / "oem_setup" / "sidebar" / "oem_setup" / "oem_setup.json").read_text(encoding="utf-8")
		)
		self.assertEqual(oem_sidebar["title"], "OEM Setup")
		self.assertEqual(oem_sidebar["module"], "OEM Setup")
		oem_links = {item.get("link_to") for item in oem_sidebar["items"]}
		self.assertIn("Make", oem_links)
		self.assertIn("Dealer Mgt Settings", oem_links)
		self.assertNotIn("Principal Settings", oem_links)
		self.assertTrue(all(item.get("icon") for item in oem_sidebar["items"]))
		oem_workspace = json.loads(
			(ROOT / "oem_setup" / "workspace" / "oem_setup" / "oem_setup.json").read_text(encoding="utf-8")
		)
		self.assertEqual(oem_workspace["module"], "OEM Setup")
		self.assertIn("<b>OEM Setup</b>", oem_workspace["content"])
		oem_icon = json.loads((ROOT / "desktop_icon" / "oem_setup.json").read_text(encoding="utf-8"))
		self.assertEqual(oem_icon["label"], "OEM Setup")
		self.assertEqual(oem_icon["link_to"], "OEM Setup")


if __name__ == "__main__":
	unittest.main()
