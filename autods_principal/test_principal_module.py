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
		self.assertIn("def preview_remote_export(", connection)
		self.assertIn("def get_remote_export(", connection)
		self.assertIn("def pull_export(", connection)
		self.assertIn("def push_decision(", writeback)
		self.assertIn("def push_target(", writeback)
		self.assertTrue((ROOT / "dealers" / "doctype" / "dealer_sync_log" / "dealer_sync_log.json").exists())
		receive = (ROOT / "dealers" / "integration.py").read_text(encoding="utf-8")
		self.assertIn("run_logged_import", receive)
		self.assertIn("persist_import_failure", receive)
		self.assertIn("rejected", receive)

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

	def test_dealers_oem_setup_and_support_modules(self):
		modules = (ROOT / "modules.txt").read_text(encoding="utf-8").splitlines()
		self.assertEqual(modules, ["Principal", "Dealers", "OEM Setup", "Support"])
		dock = json.loads(
			(ROOT / "dock" / "autods_principal" / "autods_principal.json").read_text(encoding="utf-8")
		)
		self.assertEqual(dock["doctype"], "Dock")
		self.assertEqual(dock["app"], "autods_principal")
		self.assertEqual(dock["standard"], 1)
		self.assertEqual(
			[(item["title"], item["link_to"], item["link_type"], item["icon"]) for item in dock["items"]],
			[
				("Principal", "Principal", "Sidebar", "layout-dashboard"),
				("Dealers", "Dealers", "Sidebar", "building"),
				("OEM Setup", "OEM Setup", "Sidebar", "settings"),
				("Support", "Support", "Sidebar", "shield-check"),
			],
		)
		self.assertTrue(all(item["hidden"] == 0 for item in dock["items"]))
		self.assertTrue((ROOT / "dealers" / "doctype" / "network_dealer").exists())
		self.assertFalse((ROOT / "dealers" / "doctype" / "network_warranty_claim").exists())
		self.assertFalse((ROOT / "dealers" / "report" / "claims_awaiting_decision").exists())
		self.assertTrue((ROOT / "support" / "doctype" / "network_warranty_claim").exists())
		self.assertTrue((ROOT / "support" / "doctype" / "recall_and_bulletin").exists())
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
		self.assertIn("Dealer Sync Log", links)
		self.assertIn("Dealer Sync Run", links)
		self.assertIn("Network Dealer", links)
		self.assertIn("captured-drafts", links)
		self.assertNotIn("Claims Awaiting Decision", links)
		self.assertNotIn("Network Warranty Claim", links)
		self.assertNotIn("Recall and Bulletin", links)
		self.assertNotIn("Make", links)
		self.assertNotIn("Dealer Mgt Settings", links)
		self.assertEqual(
			[item["label"] for item in sidebar["items"] if item["type"] == "Section Break"],
			["Network", "Deliveries", "Intake"],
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
		self.assertNotIn("Network Warranty Claim", workspace["content"])
		self.assertNotIn("Claims Awaiting Decision", workspace["content"])
		self.assertNotIn("Warranty", workspace["content"])
		cards = [row["label"] for row in workspace["links"] if row["type"] == "Card Break"]
		self.assertEqual(cards, ["Network", "Deliveries", "Intake"])
		workspace_links = {row.get("link_to") for row in workspace["links"]}
		self.assertIn("Network Dealer", workspace_links)
		self.assertIn("captured-drafts", workspace_links)
		self.assertNotIn("Network Warranty Claim", workspace_links)
		self.assertNotIn("Claims Awaiting Decision", workspace_links)
		icon = json.loads((ROOT / "desktop_icon" / "dealers.json").read_text(encoding="utf-8"))
		self.assertEqual(icon["label"], "Dealers")
		self.assertEqual(icon["link_to"], "Dealers")
		self.assertEqual(icon["logo_url"], "/assets/autods_principal/images/autods-logo.png")
		self.assertTrue((ROOT / "desktop_icon" / "principal.json").exists())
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
		claim = json.loads(
			(
				ROOT / "support" / "doctype" / "network_warranty_claim" / "network_warranty_claim.json"
			).read_text(encoding="utf-8")
		)
		self.assertEqual(claim["module"], "Support")
		claim_fields = {field["fieldname"] for field in claim["fields"]}
		self.assertIn("decision", claim_fields)
		self.assertIn("failed_part_return", claim_fields)
		warranty_roles = {row["role"]: row for row in claim["permissions"]}
		self.assertEqual(warranty_roles["Principal Warranty"]["write"], 1)
		self.assertEqual(warranty_roles["Principal Warranty"]["submit"], 1)
		report = json.loads(
			(
				ROOT / "support" / "report" / "claims_awaiting_decision" / "claims_awaiting_decision.json"
			).read_text(encoding="utf-8")
		)
		self.assertEqual(report["module"], "Support")
		self.assertEqual(report["ref_doctype"], "Network Warranty Claim")
		campaign = json.loads(
			(ROOT / "support" / "doctype" / "recall_and_bulletin" / "recall_and_bulletin.json").read_text(
				encoding="utf-8"
			)
		)
		self.assertEqual(campaign["module"], "Support")
		campaign_fields = {field["fieldname"] for field in campaign["fields"]}
		self.assertIn("population", campaign_fields)
		self.assertNotIn("decision", campaign_fields)
		support_sidebar = json.loads(
			(ROOT / "support" / "sidebar" / "support" / "support.json").read_text(encoding="utf-8")
		)
		self.assertEqual(support_sidebar["title"], "Support")
		self.assertEqual(support_sidebar["module"], "Support")
		support_links = {item.get("link_to") for item in support_sidebar["items"]}
		self.assertIn("Network Warranty Claim", support_links)
		self.assertIn("Claims Awaiting Decision", support_links)
		self.assertIn("captured-drafts", support_links)
		self.assertIn("Recall and Bulletin", support_links)
		self.assertEqual(
			[item["label"] for item in support_sidebar["items"] if item["type"] == "Section Break"],
			["Warranty", "Campaign"],
		)
		self.assertTrue(all(item.get("icon") for item in support_sidebar["items"]))
		support_workspace = json.loads(
			(ROOT / "support" / "workspace" / "support" / "support.json").read_text(encoding="utf-8")
		)
		self.assertEqual(support_workspace["module"], "Support")
		self.assertIn("<b>Support</b>", support_workspace["content"])
		self.assertIn("Network Warranty Claim", support_workspace["content"])
		self.assertIn("Captured Drafts", support_workspace["content"])
		self.assertIn("Recall and Bulletin", support_workspace["content"])
		support_cards = [row["label"] for row in support_workspace["links"] if row["type"] == "Card Break"]
		self.assertEqual(support_cards, ["Warranty", "Campaign"])
		support_icon = json.loads((ROOT / "desktop_icon" / "support.json").read_text(encoding="utf-8"))
		self.assertEqual(support_icon["label"], "Support")
		self.assertEqual(support_icon["link_to"], "Support")
		patches = (ROOT / "patches.txt").read_text(encoding="utf-8")
		self.assertIn("autods_principal.patches.move_warranty_to_support", patches)
		hooks = (ROOT / "hooks.py").read_text(encoding="utf-8")
		self.assertIn('"Recall and Bulletin"', hooks)
		apply_source = (ROOT / "dealer_mgt" / "autods_apply.py").read_text(encoding="utf-8")
		intake_source = (ROOT / "dealer_mgt" / "intake.py").read_text(encoding="utf-8")
		claim_source = (
			ROOT / "support" / "doctype" / "network_warranty_claim" / "network_warranty_claim.py"
		).read_text(encoding="utf-8")
		self.assertIn("captured_delivery", apply_source)
		self.assertIn("captured_delivery", intake_source)
		self.assertIn("captured_delivery", claim_source)
		self.assertIn("accepted_delivery", claim_source)
		self.assertTrue((ROOT / "dealers" / "page" / "captured_drafts" / "captured_drafts.json").exists())
		self.assertTrue((ROOT / "dealer_mgt" / "captured.py").exists())
		page = json.loads(
			(ROOT / "dealers" / "page" / "captured_drafts" / "captured_drafts.json").read_text(
				encoding="utf-8"
			)
		)
		self.assertEqual(page["module"], "Dealers")
		self.assertEqual(page["title"], "Captured Drafts")

	def test_dealer_network_patch_does_not_rename_module_def(self):
		source = (ROOT / "patches" / "rename_dealer_network_to_dealer_mgt.py").read_text(encoding="utf-8")
		self.assertIn('OLD = "Dealer Network"', source)
		self.assertIn('NEW = "Dealers"', source)
		self.assertNotIn("frappe.rename_doc", source)
		self.assertIn("Dealers", (ROOT / "modules.txt").read_text(encoding="utf-8").splitlines())
		self.assertNotIn("Dealer Network", (ROOT / "modules.txt").read_text(encoding="utf-8").splitlines())
		self.assertNotIn("Dealer Mgt", (ROOT / "modules.txt").read_text(encoding="utf-8").splitlines())

	def test_principal_module_and_dashboards(self):
		workspace = json.loads(
			(ROOT / "principal" / "workspace" / "principal" / "principal.json").read_text(encoding="utf-8")
		)
		self.assertEqual(workspace["title"], "Principal")
		self.assertEqual(workspace["module"], "Principal")
		self.assertIn("<b>Principal</b>", workspace["content"])
		self.assertIn("Network Dealers", workspace["content"])
		self.assertIn("Dealer Connections", workspace["content"])
		self.assertEqual(
			[row["number_card_name"] for row in workspace["number_cards"]],
			[
				"Network Dealers",
				"Dealer Connections",
				"Retail Deliveries",
				"Claims Awaiting Decision",
			],
		)
		workspace_links = {row.get("link_to") for row in workspace["links"]}
		self.assertIn("Principal", workspace_links)
		self.assertIn("Principal Network", workspace_links)
		self.assertIn("Principal Support", workspace_links)
		self.assertIn("Dealer Connection", workspace_links)
		sidebar = json.loads(
			(ROOT / "principal" / "sidebar" / "principal" / "principal.json").read_text(encoding="utf-8")
		)
		self.assertEqual(sidebar["title"], "Principal")
		self.assertEqual(sidebar["module"], "Principal")
		sidebar_links = {item.get("link_to") for item in sidebar["items"]}
		self.assertIn("Principal", sidebar_links)
		self.assertIn("Principal Network", sidebar_links)
		self.assertIn("Principal Support", sidebar_links)
		self.assertIn("Dealer Connection", sidebar_links)
		self.assertTrue(all(item.get("icon") for item in sidebar["items"]))
		icon = json.loads((ROOT / "desktop_icon" / "principal.json").read_text(encoding="utf-8"))
		self.assertEqual(icon["label"], "Principal")
		self.assertEqual(icon["link_to"], "Principal")
		for name, folder in (
			("Principal", "principal"),
			("Principal Network", "principal_network"),
			("Principal Support", "principal_support"),
		):
			dashboard = json.loads(
				(
					ROOT / "principal" / "principal_dashboard" / folder / f"{folder}.json"
				).read_text(encoding="utf-8")
			)
			self.assertEqual(dashboard["doctype"], "Dashboard")
			self.assertEqual(dashboard["name"], name)
			self.assertEqual(dashboard["module"], "Principal")
			self.assertTrue(dashboard["cards"])
			self.assertTrue(dashboard["charts"])
		for folder in (
			"network_dealers",
			"dealer_connections",
			"retail_deliveries",
			"claims_awaiting_decision",
		):
			card = json.loads(
				(ROOT / "principal" / "number_card" / folder / f"{folder}.json").read_text(encoding="utf-8")
			)
			self.assertEqual(card["doctype"], "Number Card")
			self.assertEqual(card["module"], "Principal")
			self.assertEqual(card["function"], "Count")
		for folder in (
			"retail_deliveries",
			"warranty_claims",
			"dealers_by_participation",
			"claims_by_decision",
		):
			chart = json.loads(
				(ROOT / "principal" / "dashboard_chart" / folder / f"{folder}.json").read_text(
					encoding="utf-8"
				)
			)
			self.assertEqual(chart["doctype"], "Dashboard Chart")
			self.assertEqual(chart["module"], "Principal")
		dealers_workspace = json.loads(
			(ROOT / "dealers" / "workspace" / "dealers" / "dealers.json").read_text(encoding="utf-8")
		)
		self.assertEqual(dealers_workspace["module"], "Dealers")
		self.assertTrue((ROOT / "oem_setup" / "workspace" / "oem_setup" / "oem_setup.json").exists())
		self.assertTrue((ROOT / "support" / "workspace" / "support" / "support.json").exists())
		self.assertFalse((ROOT / "principal" / "doctype").exists())
		connection = json.loads(
			(ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.json").read_text(
				encoding="utf-8"
			)
		)
		self.assertEqual(connection["module"], "Dealers")

	def test_principal_rename_patch_keeps_the_principal_module(self):
		source = (ROOT / "patches" / "rename_principal_to_dealers.py").read_text(encoding="utf-8")
		self.assertIn('OLD = "Principal"', source)
		self.assertIn('NEW = "Dealers"', source)
		self.assertNotIn("frappe.rename_doc", source)
		self.assertNotIn("delete_doc", source)
		self.assertIn("Principal", (ROOT / "modules.txt").read_text(encoding="utf-8").splitlines())
		self.assertIn("Dealers", (ROOT / "modules.txt").read_text(encoding="utf-8").splitlines())
		install = (ROOT / "install.py").read_text(encoding="utf-8")
		self.assertIn("rename_principal_to_dealers", install)


if __name__ == "__main__":
	unittest.main()
