# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Frappe DB checks for synchronization reporting. Skipped without a local test site."""

from __future__ import annotations

import os
import unittest

from autods_principal.test_db_guard import require_test_environment, test_environment_ready

SITE = os.environ.get("FRAPPE_SITE")
BENCH = os.environ.get("FRAPPE_BENCH")


@unittest.skipUnless(test_environment_ready(), "Frappe test environment is not available")
class TestSyncReportingDB(unittest.TestCase):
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

	def test_schema_fields_exist_after_migrate(self):
		import frappe

		self.assertTrue(frappe.db.exists("DocType", "Dealer Sync Result"))
		self.assertTrue(frappe.db.has_column("Dealer Sync Log", "business_outcome"))
		self.assertTrue(frappe.db.has_column("Dealer Sync Log", "structured_result"))
		self.assertTrue(frappe.db.has_column("Dealer Sync Log", "execution_id"))
