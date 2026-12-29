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
		self.assertTrue(frappe.db.exists("DocType", "Dealer Sync Run"))
		self.assertTrue(frappe.db.has_column("Dealer Sync Log", "business_outcome"))
		self.assertTrue(frappe.db.has_column("Dealer Sync Log", "structured_result"))
		self.assertTrue(frappe.db.has_column("Dealer Sync Log", "execution_id"))
		self.assertTrue(frappe.db.has_column("Dealer Sync Log", "failure_reason_code"))
		self.assertFalse(frappe.db.has_column("Dealer Sync Log", "results"))
		field = frappe.get_meta("Dealer Sync Log").get_field("results")
		self.assertEqual(field.fieldtype, "Table")
		self.assertEqual(field.options, "Dealer Sync Result")

	def test_rel_000_reload_persisted_child_rows(self):
		import frappe

		from autods_principal.dealer_mgt.sync_log import persist_import_execution
		from autods_principal.dealer_mgt.sync_result import build_import_result, row_result

		results = [
			row_result(
				row_number=index,
				source_doctype="Vehicle Delivery Note",
				source_reference="VDN-TEST-000{0}".format(index),
				target_document="RDR-TEST-000{0}".format(index),
				operation="skipped",
				reason_code="ALREADY_IMPORTED",
				message="already imported",
			)
			for index in range(1, 5)
		]
		results.append(
			row_result(
				row_number=5,
				source_doctype="Warranty Claim",
				source_reference="WC-TEST-0003",
				operation="rejected",
				reason_code="MISSING_DELIVERY_DEPENDENCY",
				message="No matching non-cancelled retail delivery exists for this dealer and chassis.",
			)
		)
		payload = build_import_result(results=results, execution_id="exec-db-rel-000")
		name = persist_import_execution(
			payload,
			direction="Pull",
			dealer="",
			document_type="Dealer Connection",
			local_name="CONN-TEST",
			trigger_type="Manual Pull",
		)
		frappe.db.commit()
		reloaded = frappe.get_doc("Dealer Sync Log", name)
		self.assertEqual(len(reloaded.results), 5)
		children = frappe.get_all(
			"Dealer Sync Result",
			filters={"parent": name, "parenttype": "Dealer Sync Log"},
			fields=["name", "parent", "operation", "reason_code", "source_reference", "target_document"],
		)
		self.assertEqual(len(children), 5)
		self.assertTrue(all(row.parent == name for row in children))
		skipped = [row for row in children if row.operation == "Skipped"]
		self.assertEqual(len(skipped), 4)
		self.assertTrue(all(row.target_document for row in skipped))
		rejected = [row for row in children if row.operation == "Rejected"]
		self.assertEqual(rejected[0].reason_code, "MISSING_DELIVERY_DEPENDENCY")
		self.assertEqual(reloaded.skipped_count, 4)
		self.assertEqual(reloaded.rejected_count, 1)
		frappe.delete_doc("Dealer Sync Log", name, force=True, ignore_permissions=True)
		frappe.db.commit()

	def test_rel_012_t11_reload_source_docstatus_and_known(self):
		import frappe

		from autods_principal.dealer_mgt.sync_log import persist_import_execution
		from autods_principal.dealer_mgt.sync_result import build_import_result, row_result

		self.assertTrue(frappe.db.has_column("Dealer Sync Result", "source_docstatus"))
		self.assertTrue(frappe.db.has_column("Dealer Sync Result", "source_docstatus_known"))
		results = [
			row_result(
				row_number=1,
				source_doctype="Vehicle Delivery Note",
				source_reference="VDN-TEST-0001",
				target_document="RDR-TEST-0001",
				operation="skipped",
				reason_code="ALREADY_IMPORTED",
				message="already imported",
				source_docstatus=1,
			),
			row_result(
				row_number=2,
				source_doctype="Warranty Claim",
				source_reference="WC-TEST-0003",
				operation="rejected",
				reason_code="MISSING_DELIVERY_DEPENDENCY",
				message="No matching non-cancelled retail delivery exists for this dealer and chassis.",
				source_docstatus=1,
			),
			row_result(
				row_number=3,
				source_doctype="Vehicle Delivery Note",
				source_reference="VDN-TEST-0002",
				operation="cancelled",
				reason_code="SOURCE_CANCELLED",
				message="cancelled",
				source_docstatus=2,
			),
			row_result(
				row_number=4,
				source_doctype="Vehicle Delivery Note",
				source_reference="VDN-TEST-0008",
				operation="rejected",
				reason_code="INVALID_SOURCE_DOCSTATUS",
				message="Only a submitted Vehicle Delivery Note is a network fact.",
				source_docstatus=0,
			),
			row_result(
				row_number=5,
				source_doctype="Warranty Claim",
				source_reference="WC-TEST-0099",
				operation="unprocessed",
				reason_code="UNEXPECTED_IMPORT_ERROR",
				message="unprocessed",
			),
		]
		payload = build_import_result(results=results, execution_id="exec-db-rel-012")
		name = persist_import_execution(
			payload,
			direction="Pull",
			dealer="",
			document_type="Dealer Connection",
			local_name="CONN-TEST",
			trigger_type="Manual Pull",
		)
		frappe.db.commit()
		reloaded = frappe.get_doc("Dealer Sync Log", name)
		self.assertEqual(len(reloaded.results), 5)
		by_row = {int(row.row_number): row for row in reloaded.results}
		self.assertEqual(by_row[1].source_docstatus, 1)
		self.assertEqual(by_row[1].source_docstatus_known, 1)
		self.assertEqual(by_row[2].source_docstatus, 1)
		self.assertEqual(by_row[2].source_docstatus_known, 1)
		self.assertEqual(by_row[2].reason_code, "MISSING_DELIVERY_DEPENDENCY")
		self.assertEqual(by_row[3].source_docstatus, 2)
		self.assertEqual(by_row[3].source_docstatus_known, 1)
		self.assertEqual(by_row[4].source_docstatus, 0)
		self.assertEqual(by_row[4].source_docstatus_known, 1)
		self.assertEqual(by_row[5].source_docstatus_known, 0)
		self.assertNotEqual(by_row[5].source_docstatus_known, 1)
		frappe.delete_doc("Dealer Sync Log", name, force=True, ignore_permissions=True)
		frappe.db.commit()

	def test_rel_004_reload_scheduler_aggregate(self):
		import frappe

		from autods_principal.dealer_mgt.sync_log import persist_scheduler_run
		from autods_principal.dealer_mgt.sync_result import scheduler_aggregate

		summary = scheduler_aggregate(
			[
				{
					"dealer": "",
					"connection": "",
					"execution_id": "exec-dealer",
					"sync_log": "",
					"outcome": "Partial Success",
					"technical_status": "Complete",
					"stats_available": 1,
					"created": 0,
					"skipped": 4,
					"rejected": 1,
					"total_rows": 5,
				}
			]
		)
		summary["job"] = "autods_principal.dealer_mgt.sync.pull_enabled_connections"
		summary["execution_id"] = "exec-db-rel-004"
		name = persist_scheduler_run(summary)
		frappe.db.commit()
		reloaded = frappe.get_doc("Dealer Sync Run", name)
		self.assertEqual(reloaded.business_outcome, "Partial Success")
		self.assertEqual(reloaded.eligible_dealers, 1)
		self.assertEqual(reloaded.known_total_rows, 5)
		self.assertEqual(reloaded.known_skipped, 4)
		self.assertEqual(len(reloaded.dealers), 1)
		frappe.delete_doc("Dealer Sync Run", name, force=True, ignore_permissions=True)
		frappe.db.commit()
