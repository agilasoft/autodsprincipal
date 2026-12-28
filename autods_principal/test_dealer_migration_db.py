# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Frappe DB migration checks. Skipped unless an explicit local test site is configured."""

import os
import unittest

from autods_principal.test_db_guard import require_test_environment, test_environment_ready

SITE = os.environ.get("FRAPPE_SITE")
BENCH = os.environ.get("FRAPPE_BENCH")
FIXTURE_PREFIX = "MIG-"
LEGACY_FIELDS = (
	"custom_api_key",
	"custom_api_secret",
	"custom_api_base_url",
	"custom_api_connection",
	"custom_connection_status",
	"custom_enable_integration",
)


@unittest.skipUnless(test_environment_ready(), "Frappe test environment is not available")
class TestDealerMigrationDB(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		import frappe

		require_test_environment()
		frappe.init(site=SITE, sites_path=os.path.join(BENCH, "sites"))
		frappe.connect()
		frappe.set_user("Administrator")
		cls._preexisting_custom = {
			row.fieldname
			for row in frappe.get_all("Custom Field", filters={"dt": "Network Dealer"}, fields=["fieldname"])
		}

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

		try:
			self._cleanup()
		finally:
			frappe.db.rollback()

	def _cleanup(self):
		import frappe

		for name in frappe.get_all(
			"Network Dealer", filters={"dealer_code": ["like", FIXTURE_PREFIX + "%"]}, pluck="name"
		):
			frappe.delete_doc("Network Dealer", name, force=True, ignore_permissions=True)
		for fieldname in LEGACY_FIELDS:
			if fieldname in getattr(self, "_preexisting_custom", set()) or fieldname in getattr(
				self.__class__, "_preexisting_custom", set()
			):
				continue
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
				"participation": values.pop("participation", "On AutoDS"),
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

		from autods_principal.patches.finalize_network_dealer_connectivity import execute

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
		self.assertFalse(frappe.db.get_value("Network Dealer", doc.name, "credential_destination"))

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
		self.assertFalse(frappe.db.get_value("Network Dealer", doc.name, "credential_destination"))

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

	def test_connected_native_dealer_survives_repeated_migration(self):
		import frappe
		from frappe.utils.password import set_encrypted_password

		from autods_principal.patches.finalize_network_dealer_connectivity import execute as finalize
		from autods_principal.patches.migrate_network_dealer_api_fields import execute as migrate

		doc = self._dealer("MIG-CONNECTED")
		set_encrypted_password("Network Dealer", doc.name, "native-key", "api_key")
		set_encrypted_password("Network Dealer", doc.name, "native-secret", "api_secret")
		frappe.db.set_value(
			"Network Dealer",
			doc.name,
			{
				"api_key": "**********",
				"api_secret": "*************",
				"connection_status": "Connected",
				"enable_integration": 1,
				"credential_destination": "dealer.example",
				"api_base_url": "https://dealer.example",
			},
			update_modified=False,
		)
		frappe.db.commit()
		migrate()
		finalize()
		finalize()
		frappe.db.commit()
		self.assertEqual(frappe.db.get_value("Network Dealer", doc.name, "connection_status"), "Connected")
		self.assertEqual(frappe.db.get_value("Network Dealer", doc.name, "enable_integration"), 1)
		self.assertEqual(
			frappe.db.get_value("Network Dealer", doc.name, "credential_destination"), "dealer.example"
		)

	def test_repeated_and_corrective_patches_are_idempotent(self):
		import frappe

		from autods_principal.patches.finalize_network_dealer_connectivity import execute as finalize
		from autods_principal.patches.migrate_network_dealer_api_fields import execute as migrate

		doc = self._dealer("MIG-REPEAT")
		frappe.db.set_value("Network Dealer", doc.name, "api_base_url", "", update_modified=False)
		frappe.db.commit()
		migrate()
		finalize()
		finalize()
		frappe.db.commit()
		self.assertEqual(frappe.db.get_value("Network Dealer", doc.name, "api_base_url"), "https://dealer.example")
		self.assertEqual(frappe.db.get_value("Network Dealer", doc.name, "enable_integration"), 0)

	def test_off_autods_dealer_does_not_keep_api_url(self):
		import frappe

		from autods_principal.patches.finalize_network_dealer_connectivity import execute

		doc = self._dealer("MIG-OFF", participation="Off AutoDS", site_identifier="")
		frappe.db.set_value(
			"Network Dealer",
			doc.name,
			{"api_base_url": "https://dealer.example", "participation": "Off AutoDS", "site_identifier": ""},
			update_modified=False,
		)
		frappe.db.commit()
		execute()
		frappe.db.commit()
		self.assertEqual(frappe.db.get_value("Network Dealer", doc.name, "api_base_url"), "")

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

	def test_decryption_failure_preserves_legacy_data(self):
		import frappe
		from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
		from frappe.utils.password import set_encrypted_password

		from autods_principal.patches.migrate_network_dealer_api_fields import MigrationError, execute

		create_custom_fields(
			{
				"Network Dealer": [
					{"fieldname": "custom_api_secret", "label": "Custom API Secret", "fieldtype": "Password"}
				]
			}
		)
		doc = self._dealer("MIG-DECRYPT")
		set_encrypted_password("Network Dealer", doc.name, "legacy-secret", "custom_api_secret")
		frappe.db.sql(
			"update `__Auth` set password=%s where doctype=%s and name=%s and fieldname=%s",
			("not-a-valid-ciphertext", "Network Dealer", doc.name, "custom_api_secret"),
		)
		frappe.db.commit()
		with self.assertRaises(MigrationError):
			execute()
		self.assertTrue(
			frappe.db.exists("Custom Field", {"dt": "Network Dealer", "fieldname": "custom_api_secret"})
		)
		self.assertTrue(
			frappe.db.exists(
				"__Auth",
				{"doctype": "Network Dealer", "name": doc.name, "fieldname": "custom_api_secret"},
			)
		)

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
