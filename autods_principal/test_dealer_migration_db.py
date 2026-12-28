# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Frappe DB migration checks. Skipped when no site is available."""

import os
import unittest

SITE = os.environ.get("FRAPPE_SITE")
BENCH = os.environ.get("FRAPPE_BENCH")


def _frappe_ready():
	if not SITE or not BENCH:
		return False
	try:
		import importlib.util

		return importlib.util.find_spec("frappe") is not None
	except ImportError:
		return False


@unittest.skipUnless(_frappe_ready(), "Frappe site is not available")
class TestDealerMigrationDB(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		import frappe

		frappe.init(site=SITE, sites_path=os.path.join(BENCH, "sites"))
		frappe.connect()
		frappe.set_user("Administrator")

	@classmethod
	def tearDownClass(cls):
		import frappe

		frappe.db.rollback()
		frappe.destroy()

	def setUp(self):
		import frappe

		frappe.db.rollback()
		self._cleanup()

	def tearDown(self):
		import frappe

		self._cleanup()
		frappe.db.rollback()

	def _cleanup(self):
		import frappe

		for name in frappe.get_all("Network Dealer", filters={"dealer_code": ["like", "MIG-%"]}, pluck="name"):
			frappe.delete_doc("Network Dealer", name, force=True, ignore_permissions=True)
		for fieldname in (
			"custom_api_key",
			"custom_api_secret",
			"custom_api_base_url",
			"custom_api_connection",
			"custom_connection_status",
			"custom_enable_integration",
		):
			custom = frappe.db.exists("Custom Field", {"dt": "Network Dealer", "fieldname": fieldname})
			if custom:
				frappe.delete_doc("Custom Field", custom, force=True, ignore_permissions=True)
		frappe.db.commit()

	def _dealer(self, code, **values):
		import frappe

		doc = frappe.get_doc(
			{
				"doctype": "Network Dealer",
				"dealer_code": code,
				"legal_name": code,
				"participation": "On AutoDS",
				"status": "Active",
				"site_identifier": values.pop("site_identifier", "dealer.example"),
				**values,
			}
		)
		doc.insert()
		return doc

	def test_corrective_patch_fills_api_base_url_and_keeps_native_secret(self):
		import frappe
		from frappe.utils.password import get_decrypted_password, set_encrypted_password

		from autods_principal.patches.correct_network_dealer_api_fields import execute

		doc = self._dealer("MIG-NATIVE")
		set_encrypted_password("Network Dealer", doc.name, "native-secret-value", "api_secret")
		frappe.db.set_value("Network Dealer", doc.name, "api_secret", "*" * 19, update_modified=False)
		frappe.db.set_value("Network Dealer", doc.name, "api_base_url", "", update_modified=False)
		frappe.db.commit()
		execute()
		frappe.db.commit()
		url = frappe.db.get_value("Network Dealer", doc.name, "api_base_url")
		secret = get_decrypted_password("Network Dealer", doc.name, "api_secret")
		self.assertEqual(url, "https://dealer.example")
		self.assertEqual(secret, "native-secret-value")

	def test_legacy_encrypted_credentials_migrate_and_cleanup(self):
		import frappe
		from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
		from frappe.utils.password import get_decrypted_password, set_encrypted_password

		from autods_principal.patches.migrate_network_dealer_api_fields import execute

		create_custom_fields(
			{
				"Network Dealer": [
					{"fieldname": "custom_api_key", "label": "Custom API Key", "fieldtype": "Password"},
					{"fieldname": "custom_api_secret", "label": "Custom API Secret", "fieldtype": "Password"},
					{"fieldname": "custom_api_connection", "label": "API Connection", "fieldtype": "Section Break"},
				]
			}
		)
		doc = self._dealer("MIG-LEGACY")
		set_encrypted_password("Network Dealer", doc.name, "legacy-key", "custom_api_key")
		set_encrypted_password("Network Dealer", doc.name, "legacy-secret", "custom_api_secret")
		frappe.db.commit()
		execute()
		frappe.db.commit()
		self.assertEqual(get_decrypted_password("Network Dealer", doc.name, "api_key"), "legacy-key")
		self.assertEqual(get_decrypted_password("Network Dealer", doc.name, "api_secret"), "legacy-secret")
		self.assertFalse(frappe.db.exists("Custom Field", {"dt": "Network Dealer", "fieldname": "custom_api_key"}))
		self.assertFalse(
			frappe.db.exists("Custom Field", {"dt": "Network Dealer", "fieldname": "custom_api_connection"})
		)

	def test_native_credentials_are_not_overwritten_on_conflict(self):
		import frappe
		from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
		from frappe.utils.password import get_decrypted_password, set_encrypted_password

		from autods_principal.patches.migrate_network_dealer_api_fields import execute

		create_custom_fields(
			{
				"Network Dealer": [
					{"fieldname": "custom_api_secret", "label": "Custom API Secret", "fieldtype": "Password"}
				]
			}
		)
		doc = self._dealer("MIG-CONFLICT")
		set_encrypted_password("Network Dealer", doc.name, "native-keep", "api_secret")
		set_encrypted_password("Network Dealer", doc.name, "legacy-other", "custom_api_secret")
		frappe.db.commit()
		execute()
		frappe.db.commit()
		self.assertEqual(get_decrypted_password("Network Dealer", doc.name, "api_secret"), "native-keep")

	def test_repeated_and_corrective_patches_are_idempotent(self):
		import frappe

		from autods_principal.patches.correct_network_dealer_api_fields import execute as correct
		from autods_principal.patches.migrate_network_dealer_api_fields import execute as migrate

		doc = self._dealer("MIG-REPEAT")
		frappe.db.set_value("Network Dealer", doc.name, "api_base_url", "", update_modified=False)
		frappe.db.commit()
		migrate()
		correct()
		correct()
		frappe.db.commit()
		self.assertEqual(frappe.db.get_value("Network Dealer", doc.name, "api_base_url"), "https://dealer.example")
		self.assertEqual(frappe.db.get_value("Network Dealer", doc.name, "enable_integration"), 0)

	def test_missing_legacy_password_does_not_block_when_auth_row_absent(self):
		import frappe
		from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

		from autods_principal.patches.migrate_network_dealer_api_fields import execute

		create_custom_fields(
			{
				"Network Dealer": [
					{"fieldname": "custom_api_key", "label": "Custom API Key", "fieldtype": "Password"}
				]
			}
		)
		doc = self._dealer("MIG-ABSENT")
		frappe.db.commit()
		execute()
		frappe.db.commit()
		self.assertEqual(frappe.db.get_value("Network Dealer", doc.name, "api_base_url"), "https://dealer.example")

	def test_missing_native_schema_fails_explicitly(self):
		from autods_principal.patches.migrate_network_dealer_api_fields import (
			MigrationError,
			_require_native_schema,
		)

		class FakeDB:
			def has_column(self, doctype, field):
				return False

		class FakeFrappe:
			db = FakeDB()

		with self.assertRaises(MigrationError):
			_require_native_schema(FakeFrappe())


if __name__ == "__main__":
	unittest.main()
