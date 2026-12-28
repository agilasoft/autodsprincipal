# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Frappe DB checks for Network Dealer and Dealer Connection behavior."""

from __future__ import annotations

import os
import threading
import unittest
from autods_principal.test_db_guard import require_test_environment, test_environment_ready

SITE = os.environ.get("FRAPPE_SITE")
BENCH = os.environ.get("FRAPPE_BENCH")
FIXTURE_PREFIX = "CONN-"
KEY = "conn-api-key"
SECRET = "conn-api-secret"


@unittest.skipUnless(test_environment_ready(), "Frappe test environment is not available")
class TestDealerConnectionDB(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		import frappe

		require_test_environment()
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

		try:
			self._cleanup()
		finally:
			frappe.db.rollback()

	def _cleanup(self):
		import frappe

		for name in frappe.get_all(
			"Dealer Connection", filters={"dealer": ["like", FIXTURE_PREFIX + "%"]}, pluck="name"
		):
			frappe.delete_doc("Dealer Connection", name, force=True, ignore_permissions=True)
		for name in frappe.get_all(
			"Network Dealer", filters={"dealer_code": ["like", FIXTURE_PREFIX + "%"]}, pluck="name"
		):
			frappe.delete_doc("Network Dealer", name, force=True, ignore_permissions=True)
		frappe.db.commit()

	def _dealer(self, code, **values):
		import frappe

		payload = {
			"doctype": "Network Dealer",
			"dealer_code": code,
			"legal_name": code,
			"participation": "On AutoDS",
			"status": "Active",
			"site_identifier": "dealer.example",
			"api_key": KEY,
			"api_secret": SECRET,
			"company_map": [{"remote_company": "North Motors", "site_identifier": "dealer.example"}],
		}
		payload.update(values)
		doc = frappe.get_doc(payload)
		doc.insert()
		frappe.db.commit()
		return frappe.get_doc("Network Dealer", doc.name)

	def test_new_dealer_binds_both_credentials_to_the_endpoint(self):
		doc = self._dealer("CONN-BIND")
		self.assertEqual(doc.credential_destination, "dealer.example")

	def test_partial_replace_after_hostname_change_keeps_old_destination(self):
		import frappe

		doc = self._dealer("CONN-PARTIAL")
		doc.site_identifier = "other.example"
		doc.company_map[0].site_identifier = "other.example"
		doc.api_key = "rotated-key"
		doc.api_secret = "*" * len(SECRET)
		doc.save()
		frappe.db.commit()
		fresh = frappe.get_doc("Network Dealer", doc.name)
		self.assertEqual(fresh.site_identifier, "other.example")
		self.assertEqual(fresh.credential_destination, "dealer.example")
		self.assertEqual(fresh.connection_status, "Not Tested")

	def test_replacing_both_credentials_authorizes_the_new_endpoint(self):
		import frappe

		doc = self._dealer("CONN-BOTH")
		doc.site_identifier = "other.example"
		doc.company_map[0].site_identifier = "other.example"
		doc.api_key = "rotated-key"
		doc.api_secret = "rotated-secret"
		doc.save()
		frappe.db.commit()
		fresh = frappe.get_doc("Network Dealer", doc.name)
		self.assertEqual(fresh.credential_destination, "other.example")

	def test_forged_status_and_timestamps_are_restored(self):
		import frappe

		doc = self._dealer("CONN-FORGE")
		doc.connection_status = "Connected"
		doc.last_connection_test = "2026-01-01 00:00:00"
		doc.last_connection_error = "forged"
		doc.connection_revision = 99
		doc.credential_destination = "evil.example"
		doc.save()
		frappe.db.commit()
		fresh = frappe.get_doc("Network Dealer", doc.name)
		self.assertEqual(fresh.connection_status, "Not Tested")
		self.assertNotEqual(str(fresh.last_connection_test or ""), "2026-01-01 00:00:00")
		self.assertNotEqual(fresh.last_connection_error, "forged")
		self.assertNotEqual(fresh.connection_revision, 99)
		self.assertEqual(fresh.credential_destination, "dealer.example")

	def test_encrypted_password_replace_and_remove(self):
		import frappe
		from frappe.utils.password import get_decrypted_password

		doc = self._dealer("CONN-PASS")
		doc.api_secret = "replacement-secret"
		doc.save()
		frappe.db.commit()
		self.assertEqual(get_decrypted_password("Network Dealer", doc.name, "api_secret"), "replacement-secret")
		doc = frappe.get_doc("Network Dealer", doc.name)
		doc.api_secret = ""
		doc.save()
		frappe.db.commit()
		self.assertFalse(frappe.db.get_value("Network Dealer", doc.name, "credential_destination"))

	def test_suspend_and_reactivate_clear_connected(self):
		import frappe

		doc = self._dealer("CONN-SUSPEND")
		frappe.db.set_value(
			"Network Dealer",
			doc.name,
			{"connection_status": "Connected", "enable_integration": 1},
			update_modified=False,
		)
		frappe.db.commit()
		doc = frappe.get_doc("Network Dealer", doc.name)
		doc.status = "Suspended"
		doc.save()
		frappe.db.commit()
		fresh = frappe.get_doc("Network Dealer", doc.name)
		self.assertEqual(fresh.connection_status, "Not Tested")
		self.assertEqual(fresh.enable_integration, 0)
		fresh.status = "Active"
		fresh.save()
		frappe.db.commit()
		again = frappe.get_doc("Network Dealer", doc.name)
		self.assertEqual(again.connection_status, "Not Tested")
		self.assertEqual(again.get_password("api_secret"), SECRET)

	def test_empty_company_map_cannot_enable_integration(self):
		import frappe

		doc = self._dealer("CONN-MAP", company_map=[])
		frappe.db.set_value(
			"Network Dealer",
			doc.name,
			{"connection_status": "Connected", "credential_destination": "dealer.example"},
			update_modified=False,
		)
		frappe.db.commit()
		doc = frappe.get_doc("Network Dealer", doc.name)
		doc.enable_integration = 1
		with self.assertRaises(frappe.ValidationError):
			doc.save()

	def test_failed_test_disables_integration(self):
		import frappe

		from autods_principal.dealers.doctype.network_dealer.network_dealer import persist_connection_test

		doc = self._dealer("CONN-FAIL")
		frappe.db.set_value(
			"Network Dealer",
			doc.name,
			{"connection_status": "Connected", "enable_integration": 1},
			update_modified=False,
		)
		frappe.db.commit()
		fresh = frappe.get_doc("Network Dealer", doc.name)
		from autods_principal.dealers.doctype.network_dealer.network_dealer import _connection_snapshot

		result = persist_connection_test(
			fresh.name,
			fresh.connection_revision,
			_connection_snapshot(fresh),
			{"ok": 0, "error": "failed", "failure_category": "auth", "checks": {}},
			(KEY, SECRET),
		)
		frappe.db.commit()
		self.assertEqual(result["status"], "Failed")
		self.assertEqual(frappe.db.get_value("Network Dealer", doc.name, "enable_integration"), 0)

	def test_unauthorized_user_cannot_change_connection_or_test(self):
		import frappe

		doc = self._dealer("CONN-AUTHZ")
		user = "conn-network@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": user,
					"first_name": "Conn",
					"send_welcome_email": 0,
					"roles": [{"role": "Principal Network Manager"}],
				}
			).insert()
			frappe.db.commit()
		frappe.set_user(user)
		try:
			dealer = frappe.get_doc("Network Dealer", doc.name)
			dealer.api_key = "stolen-key"
			with self.assertRaises(frappe.PermissionError):
				dealer.save()
			with self.assertRaises(frappe.PermissionError):
				dealer.test_connection()
		finally:
			frappe.set_user("Administrator")

	def _connected_result(self):
		return {
			"ok": 1,
			"status": "Connected",
			"checks": {"ping": {"ok": 1}, "auth": {"ok": 1}, "companies": []},
			"error": "",
			"failure_category": "",
		}

	def _persist_after_change(self, mutate):
		import frappe

		from autods_principal.dealers.doctype.network_dealer.network_dealer import (
			_connection_snapshot,
			persist_connection_test,
		)

		doc = self._dealer("CONN-RACE")
		revision = doc.connection_revision
		snapshot = _connection_snapshot(doc)
		mutate(doc)
		frappe.db.commit()
		result = persist_connection_test(doc.name, revision, snapshot, self._connected_result(), (KEY, SECRET))
		frappe.db.commit()
		return result, frappe.get_doc("Network Dealer", doc.name)

	def test_endpoint_change_during_test_is_stale(self):
		def mutate(doc):
			doc.site_identifier = "other.example"
			doc.company_map[0].site_identifier = "other.example"
			doc.api_key = KEY
			doc.api_secret = SECRET
			doc.save()

		result, fresh = self._persist_after_change(mutate)
		self.assertEqual(result["failure_category"], "stale")
		self.assertNotEqual(fresh.connection_status, "Connected")

	def test_credential_change_during_test_is_stale(self):
		def mutate(doc):
			doc.api_secret = "changed-secret"
			doc.save()

		result, fresh = self._persist_after_change(mutate)
		self.assertEqual(result["failure_category"], "stale")
		self.assertNotEqual(fresh.connection_status, "Connected")

	def test_company_map_change_during_test_is_stale(self):
		def mutate(doc):
			doc.append("company_map", {"remote_company": "South Motors", "site_identifier": "dealer.example"})
			doc.save()

		result, fresh = self._persist_after_change(mutate)
		self.assertEqual(result["failure_category"], "stale")
		self.assertNotEqual(fresh.connection_status, "Connected")

	def test_suspension_during_test_is_stale(self):
		def mutate(doc):
			doc.status = "Suspended"
			doc.save()

		result, fresh = self._persist_after_change(mutate)
		self.assertEqual(result["failure_category"], "stale")
		self.assertEqual(fresh.status, "Suspended")
		self.assertNotEqual(fresh.connection_status, "Connected")

	def test_change_then_reversion_still_stales_the_original_test(self):
		import frappe

		from autods_principal.dealers.doctype.network_dealer.network_dealer import (
			_connection_snapshot,
			persist_connection_test,
		)

		doc = self._dealer("CONN-REVERT")
		revision = doc.connection_revision
		snapshot = _connection_snapshot(doc)
		doc.site_identifier = "other.example"
		doc.company_map[0].site_identifier = "other.example"
		doc.api_key = KEY
		doc.api_secret = SECRET
		doc.save()
		doc = frappe.get_doc("Network Dealer", doc.name)
		doc.site_identifier = "dealer.example"
		doc.company_map[0].site_identifier = "dealer.example"
		doc.api_key = KEY
		doc.api_secret = SECRET
		doc.save()
		frappe.db.commit()
		result = persist_connection_test(doc.name, revision, snapshot, self._connected_result(), (KEY, SECRET))
		frappe.db.commit()
		self.assertEqual(result["failure_category"], "stale")

	def test_failed_test_racing_enablement_leaves_integration_off(self):
		import frappe

		from autods_principal.dealers.doctype.network_dealer.network_dealer import (
			_connection_snapshot,
			persist_connection_test,
		)

		doc = self._dealer("CONN-ENABLE")
		frappe.db.set_value(
			"Network Dealer",
			doc.name,
			{"connection_status": "Connected"},
			update_modified=False,
		)
		frappe.db.commit()
		fresh = frappe.get_doc("Network Dealer", doc.name)
		revision = fresh.connection_revision
		snapshot = _connection_snapshot(fresh)
		fresh.enable_integration = 1
		fresh.save()
		frappe.db.commit()
		result = persist_connection_test(
			fresh.name,
			revision,
			snapshot,
			{"ok": 0, "error": "failed", "failure_category": "auth", "checks": {}},
			(KEY, SECRET),
		)
		frappe.db.commit()
		self.assertIn(result.get("failure_category"), {"stale", "auth"})
		self.assertEqual(frappe.db.get_value("Network Dealer", doc.name, "enable_integration"), 0)

	def test_simultaneous_tests_keep_the_observed_revision(self):
		import frappe

		from autods_principal.dealers.doctype.network_dealer.network_dealer import (
			_connection_snapshot,
			persist_connection_test,
		)

		doc = self._dealer("CONN-SIMUL")
		revision = doc.connection_revision
		snapshot = _connection_snapshot(doc)
		results = []
		errors = []

		def run(ok):
			frappe.init(site=SITE, sites_path=os.path.join(BENCH, "sites"))
			frappe.connect()
			frappe.set_user("Administrator")
			try:
				payload = self._connected_result() if ok else {
					"ok": 0,
					"error": "failed",
					"failure_category": "auth",
					"checks": {},
				}
				results.append(persist_connection_test(doc.name, revision, snapshot, payload, (KEY, SECRET)))
				frappe.db.commit()
			except Exception as exc:
				errors.append(exc)
			finally:
				frappe.destroy()

		first = threading.Thread(target=run, args=(True,))
		second = threading.Thread(target=run, args=(False,))
		first.start()
		second.start()
		first.join()
		second.join()
		self.assertEqual(errors, [])
		self.assertEqual(len(results), 2)
		frappe.db.commit()
		final = frappe.db.get_value("Network Dealer", doc.name, "connection_status")
		self.assertIn(final, ("Connected", "Failed"), results)

	def test_locked_reload_sees_latest_committed_endpoint(self):
		import frappe

		doc = self._dealer("CONN-LOCK")
		frappe.db.get_value("Network Dealer", doc.name, "name", for_update=True)
		other = {"done": False}

		def writer():
			frappe.init(site=SITE, sites_path=os.path.join(BENCH, "sites"))
			frappe.connect()
			frappe.set_user("Administrator")
			try:
				changed = frappe.get_doc("Network Dealer", doc.name)
				changed.site_identifier = "other.example"
				changed.company_map[0].site_identifier = "other.example"
				changed.api_key = KEY
				changed.api_secret = SECRET
				changed.save()
				frappe.db.commit()
				other["done"] = True
			finally:
				frappe.destroy()

		thread = threading.Thread(target=writer)
		thread.start()
		thread.join(timeout=1)
		self.assertFalse(other["done"])
		frappe.db.commit()
		thread.join(timeout=10)
		self.assertTrue(other["done"])
		frappe.db.get_value("Network Dealer", doc.name, "name", for_update=True)
		fresh = frappe.get_doc("Network Dealer", doc.name)
		fresh.reload()
		self.assertEqual(fresh.site_identifier, "other.example")

	def test_dealer_connection_partial_replace_does_not_rebind(self):
		import frappe

		dealer = self._dealer("CONN-DC")
		connection = frappe.get_doc(
			{
				"doctype": "Dealer Connection",
				"dealer": dealer.name,
				"autods_url": "https://dealer.example",
				"api_key": KEY,
				"api_secret": SECRET,
				"enabled": 1,
			}
		)
		connection.insert()
		frappe.db.commit()
		connection = frappe.get_doc("Dealer Connection", connection.name)
		self.assertEqual(connection.credential_destination, "https://dealer.example")
		connection.autods_url = "https://other.example"
		connection.api_key = "rotated-key"
		connection.api_secret = "*" * len(SECRET)
		connection.save()
		frappe.db.commit()
		fresh = frappe.get_doc("Dealer Connection", connection.name)
		self.assertEqual(fresh.credential_destination, "https://dealer.example")
		payload = fresh.connection_payload()
		self.assertEqual(payload["credential_destination"], "https://dealer.example")
		from autods_principal.autods_remote import logged_user
		from autods_principal.rules import PrincipalError

		with self.assertRaises(PrincipalError) as caught:
			logged_user(payload)
		self.assertEqual(caught.exception.category, "authorization")


if __name__ == "__main__":
	unittest.main()
