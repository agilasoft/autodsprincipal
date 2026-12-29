# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Acceptance checks for synchronization reporting corrections. Fixtures are synthetic."""

from __future__ import annotations

import time
import types
import unittest
from unittest.mock import Mock, patch

from autods_principal.dealer_mgt.sync_result import (
	MISSING_DELIVERY_MESSAGE,
	REASON_ALREADY_IMPORTED,
	REASON_MISSING_DELIVERY_DEPENDENCY,
	REASON_REMOTE_TIMEOUT,
	REASON_UNEXPECTED_IMPORT_ERROR,
	classify_scheduler_outcome,
	row_result,
	scheduler_aggregate,
)
from autods_principal.rules import PrincipalError
import autods_principal.test_sync_reporting as reporting
from autods_principal.test_sync_reporting import (
	CHASSIS_A,
	CHASSIS_B,
	CHASSIS_C,
	DEALER,
	MAKE,
	SITE,
	FakeDoc,
	claim_row,
	delivery_row,
	five_row_export,
	reset_store,
)


def store():
	return reporting.STORE


def reload_log(name):
	return reporting.STORE.docs[("Dealer Sync Log", name)]


def persist_five_row_repeat():
	from autods_principal.dealer_mgt.autods_apply import apply_rows
	from autods_principal.dealer_mgt.import_run import run_logged_import

	apply_rows(
		DEALER,
		{
			"site_identifier": SITE,
			"deliveries": [
				delivery_row("VDN-TEST-0001", CHASSIS_A),
				delivery_row("VDN-TEST-0002", CHASSIS_B),
			],
			"claims": [
				claim_row("WC-TEST-0001", CHASSIS_A),
				claim_row("WC-TEST-0002", CHASSIS_B),
			],
		},
		allow_empty=True,
	)
	first = run_logged_import(
		dealer=DEALER,
		payload=five_row_export(),
		direction="Pull",
		document_type="Dealer Connection",
		local_name="CONN-1",
		connection="CONN-1",
		trigger_type="Manual Pull",
	)
	second = run_logged_import(
		dealer=DEALER,
		payload=five_row_export(),
		direction="Pull",
		document_type="Dealer Connection",
		local_name="CONN-1",
		connection="CONN-1",
		trigger_type="Manual Pull",
	)
	return first, second


class TestRel000ChildPersistence(unittest.TestCase):
	def setUp(self):
		reset_store()

	def test_rel_000_t01_to_t06_persist_and_repeat(self):
		first, second = persist_five_row_repeat()
		self.assertEqual(first["total_rows"], 5)
		self.assertEqual(first["structured_result"], 1)
		log = reload_log(first["sync_log"])
		self.assertEqual(len(log.results), 5)
		self.assertEqual(len(log.results), first["total_rows"])
		for row in log.results:
			self.assertEqual(row.get("parent") or first["sync_log"], first["sync_log"])
		skipped = [row for row in log.results if row["operation"] == "Skipped"]
		self.assertEqual(len(skipped), 4)
		self.assertTrue(all(row.get("target_document") for row in skipped))
		rejected = [row for row in log.results if row["operation"] == "Rejected"]
		self.assertEqual(len(rejected), 1)
		self.assertEqual(rejected[0]["reason_code"], REASON_MISSING_DELIVERY_DEPENDENCY)
		self.assertEqual(rejected[0]["source_reference"], "WC-TEST-0003")
		self.assertEqual(log._values["created_count"], 0)
		self.assertEqual(log._values["skipped_count"], 4)
		self.assertEqual(log._values["rejected_count"], 1)
		self.assertNotEqual(first["execution_id"], second["execution_id"])
		second_log = reload_log(second["sync_log"])
		self.assertEqual(len(second_log.results), 5)
		self.assertEqual(store().count("Dealer Sync Log"), 2)
		self.assertEqual(sum(len(doc.results) for (dt, _n), doc in store().docs.items() if dt == "Dealer Sync Log"), 10)

	def test_rel_000_t07_missing_table_metadata_fails(self):
		from autods_principal.dealer_mgt.sync_log import write_sync_log
		from autods_principal.test_sync_reporting import _install_frappe_stub

		frappe = _install_frappe_stub()

		def get_meta(doctype):
			return types.SimpleNamespace(get_field=lambda fieldname: None)

		frappe.get_meta = get_meta
		from autods_principal.dealer_mgt import sync_log

		sync_log.frappe = frappe
		with self.assertRaises(PrincipalError):
			write_sync_log(
				direction="Pull",
				dealer=DEALER,
				document_type="Dealer Connection",
				local_name="CONN-1",
				outcome="Failed",
				message="missing table",
				structured_result=1,
				stats_available=1,
				counters={"total_rows": 1, "created": 1, "updated": 0, "skipped": 0, "cancelled": 0, "rejected": 0, "conflicts": 0, "unprocessed": 0, "warnings": 0},
				results=[
					row_result(
						row_number=1,
						source_doctype="Vehicle Delivery Note",
						source_reference="VDN-TEST-0001",
						operation="created",
						reason_code="CREATED",
						message="created",
					)
				],
			)


class TestRel001RollbackCounters(unittest.TestCase):
	def setUp(self):
		reset_store()

	def _interrupt_after_two_creates(self):
		from autods_principal.dealer_mgt import autods_apply
		from autods_principal.dealer_mgt.import_run import run_logged_import
		from autods_principal.dealer_mgt.sync_result import ImportInterrupted

		original = autods_apply._accept_claim

		def boom(*args, **kwargs):
			raise RuntimeError("synthetic interruption")

		with patch.object(autods_apply, "_accept_claim", boom):
			with self.assertRaises(ImportInterrupted):
				run_logged_import(
					dealer=DEALER,
					payload={
						"site_identifier": SITE,
						"deliveries": [
							delivery_row("VDN-TEST-0001", CHASSIS_A),
							delivery_row("VDN-TEST-0002", CHASSIS_B),
						],
						"claims": [claim_row("WC-TEST-0001", CHASSIS_A)],
					},
					direction="Pull",
					document_type="Dealer Connection",
					local_name="CONN-1",
					trigger_type="Manual Pull",
					commit_on_failure=True,
				)
		del original

	def test_rel_001_t01_and_t04_rolled_back_creates_are_unprocessed(self):
		self._interrupt_after_two_creates()
		self.assertEqual(store().count("Retail Delivery Report"), 0)
		log = [doc for (dt, _n), doc in store().docs.items() if dt == "Dealer Sync Log"][0]
		self.assertEqual(log._values.get("created_count"), 0)
		self.assertEqual(log._values.get("unprocessed_count"), 3)
		self.assertEqual(log._values.get("total_rows"), 3)
		self.assertEqual((log._values.get("created_count") or 0) + (log._values.get("skipped_count") or 0), 0)

	def test_rel_001_t02_child_operations_reconcile(self):
		self._interrupt_after_two_creates()
		log = [doc for (dt, _n), doc in store().docs.items() if dt == "Dealer Sync Log"][0]
		ops = [row["operation"] for row in log.results]
		self.assertEqual(ops.count("Unprocessed"), 3)
		self.assertEqual(ops.count("Created"), 0)
		self.assertEqual(len(log.results), log._values.get("total_rows"))

	def test_rel_001_t03_skipped_existing_remain_identifiable(self):
		from autods_principal.dealer_mgt.autods_apply import apply_rows
		from autods_principal.dealer_mgt import autods_apply
		from autods_principal.dealer_mgt.import_run import run_logged_import
		from autods_principal.dealer_mgt.sync_result import ImportInterrupted

		apply_rows(
			DEALER,
			{
				"site_identifier": SITE,
				"deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A)],
				"claims": [],
			},
			allow_empty=True,
		)
		existing = [name for (dt, name) in store().docs if dt == "Retail Delivery Report"][0]

		def boom(*args, **kwargs):
			raise RuntimeError("synthetic interruption")

		with patch.object(autods_apply, "_accept_claim", boom):
			with self.assertRaises(ImportInterrupted):
				run_logged_import(
					dealer=DEALER,
					payload={
						"site_identifier": SITE,
						"deliveries": [
							delivery_row("VDN-TEST-0001", CHASSIS_A),
							delivery_row("VDN-TEST-0002", CHASSIS_B),
						],
						"claims": [claim_row("WC-TEST-0001", CHASSIS_A)],
					},
					direction="Pull",
					document_type="Dealer Connection",
					local_name="CONN-1",
					trigger_type="Manual Pull",
				)
		self.assertIn(("Retail Delivery Report", existing), store().docs)
		log = [doc for (dt, _n), doc in store().docs.items() if dt == "Dealer Sync Log"][-1]
		skipped = [row for row in log.results if row["operation"] == "Skipped"]
		self.assertEqual(len(skipped), 1)
		self.assertEqual(skipped[0]["target_document"], existing)


class TestRel002DealerBoundaries(unittest.TestCase):
	def setUp(self):
		reset_store()
		store().docs[("Network Dealer", "D2")] = FakeDoc(
			store(),
			{
				"doctype": "Network Dealer",
				"name": "D2",
				"participation": "On AutoDS",
				"status": "Active",
				"site_identifier": "dealer-two.example",
				"dealer_code": "D2",
			},
		)
		store().docs[("Dealer Make Appointment", "APT-2")] = FakeDoc(
			store(),
			{
				"doctype": "Dealer Make Appointment",
				"name": "APT-2",
				"dealer": "D2",
				"make": MAKE,
				"start_date": "2026-01-01",
				"end_date": "2026-12-31",
			},
		)
		store().snapshot()

	def test_rel_002_t01_t02_t03_later_failure_keeps_earlier_dealer(self):
		from autods_principal.dealer_mgt.import_run import run_logged_import
		from autods_principal.dealer_mgt import sync
		from autods_principal.test_sync_reporting import _install_frappe_stub

		frappe = _install_frappe_stub()
		first = run_logged_import(
			dealer=DEALER,
			payload={
				"site_identifier": SITE,
				"deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A)],
				"claims": [],
			},
			direction="Pull",
			document_type="Dealer Connection",
			local_name="CONN-1",
			connection="CONN-1",
			trigger_type="Scheduled Pull",
		)
		frappe.db.commit()
		docs = {
			"CONN-1": types.SimpleNamespace(dealer=DEALER, pull_export=Mock(return_value=first)),
			"CONN-2": types.SimpleNamespace(
				dealer="D2",
				pull_export=Mock(side_effect=Exception("dealer two failed")),
			),
			"CONN-3": types.SimpleNamespace(
				dealer="D2",
				pull_export=Mock(
					return_value={
						"dealer": "D2",
						"connection": "CONN-3",
						"outcome": "No Changes",
						"technical_status": "Complete",
						"stats_available": 1,
						"created": 0,
						"updated": 0,
						"skipped": 0,
						"cancelled": 0,
						"rejected": 0,
						"conflicts": 0,
						"unprocessed": 0,
						"warnings": 0,
						"total_rows": 0,
						"execution_id": "exec-3",
						"sync_log": "DSL-TEST-0003",
					}
				),
			),
		}
		def fail_dealer_two():
			frappe.flags.autods_sync_result = {
				"dealer": "D2",
				"connection": "CONN-2",
				"execution_id": "exec-2",
				"sync_log": "DSL-TEST-FAIL",
				"outcome": "Failed",
				"technical_status": "Failed",
				"stats_available": 0,
				"reason_code": REASON_UNEXPECTED_IMPORT_ERROR,
			}
			raise Exception("dealer two failed")

		docs["CONN-2"].pull_export = Mock(side_effect=fail_dealer_two)
		original_get_doc = frappe.get_doc

		def get_doc(*args, **kwargs):
			if args and isinstance(args[0], dict):
				return original_get_doc(*args, **kwargs)
			if len(args) >= 2 and args[0] == "Dealer Connection":
				return docs[args[1]]
			return original_get_doc(*args, **kwargs)

		frappe.get_all = lambda *args, **kwargs: ["CONN-1", "CONN-2", "CONN-3"]
		frappe.get_doc = get_doc
		sync.frappe = frappe
		summary = sync.pull_enabled_connections()
		self.assertEqual(store().count("Retail Delivery Report"), 1)
		self.assertTrue(first["sync_log"])
		self.assertIn(("Dealer Sync Log", first["sync_log"]), store().docs)
		self.assertEqual(summary["failed_dealers"], 1)
		self.assertEqual(summary["successful_dealers"], 1)
		self.assertEqual(summary["no_change_dealers"], 1)
		self.assertEqual(summary["outcome"], "Partial Success")
		docs["CONN-3"].pull_export.assert_called_once()
		failed = [row for row in summary["dealers"] if row["connection"] == "CONN-2"][0]
		self.assertEqual(failed["sync_log"], "DSL-TEST-FAIL")
		self.assertEqual(failed["execution_id"], "exec-2")


class TestRel003TransactionErrors(unittest.TestCase):
	def setUp(self):
		reset_store()

	def test_rel_003_t01_commit_failure_is_not_ignored(self):
		from autods_principal.dealer_mgt.import_run import run_logged_import
		from autods_principal.dealer_mgt.sync_result import ImportInterrupted, SyncExecutionError

		store().fail_commit = True
		from autods_principal.dealer_mgt import autods_apply

		with patch.object(autods_apply, "_accept_claim", side_effect=RuntimeError("boom")):
			with self.assertRaises((RuntimeError, ImportInterrupted, SyncExecutionError)):
				run_logged_import(
					dealer=DEALER,
					payload={
						"site_identifier": SITE,
						"deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A)],
						"claims": [claim_row("WC-TEST-0001", CHASSIS_A)],
					},
					direction="Pull",
					document_type="Dealer Connection",
					local_name="CONN-1",
					commit_on_failure=True,
				)

	def test_rel_003_t02_t03_rollback_failure_stops_processing(self):
		from autods_principal.dealer_mgt.import_run import run_logged_import
		from autods_principal.dealer_mgt import autods_apply

		store().fail_rollback = True
		with patch.object(autods_apply, "_accept_claim", side_effect=RuntimeError("boom")):
			with self.assertRaises(RuntimeError):
				run_logged_import(
					dealer=DEALER,
					payload={
						"site_identifier": SITE,
						"deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A)],
						"claims": [claim_row("WC-TEST-0001", CHASSIS_A)],
					},
					direction="Pull",
					document_type="Dealer Connection",
					local_name="CONN-1",
					commit_on_failure=True,
				)
		self.assertEqual(store().count("Dealer Sync Log"), 0)


class TestRel004ToRel007Scheduler(unittest.TestCase):
	def test_rel_005_every_specified_combination(self):
		cases = [
			(["Success"], "Success"),
			(["Success", "Success"], "Success"),
			(["Success", "No Changes"], "Success"),
			(["No Changes"], "No Changes"),
			(["No Changes", "No Changes"], "No Changes"),
			(["Success", "Partial Success"], "Partial Success"),
			(["No Changes", "Partial Success"], "Partial Success"),
			(["Partial Success", "Partial Success"], "Partial Success"),
			(["Success", "Failed"], "Partial Success"),
			(["No Changes", "Failed"], "Partial Success"),
			(["Partial Success", "Failed"], "Partial Success"),
			(["Failed", "Failed"], "Failed"),
			([], "No Changes"),
		]
		for outcomes, expected in cases:
			self.assertEqual(classify_scheduler_outcome(outcomes), expected, outcomes)
			summary = scheduler_aggregate(
				[{"outcome": value, "technical_status": "Complete", "stats_available": 1, "total_rows": 0} for value in outcomes]
			)
			self.assertEqual(summary["outcome"], expected, outcomes)

	def test_rel_006_unknown_stats_are_not_zero(self):
		empty = scheduler_aggregate(
			[{"dealer": "D1", "outcome": "No Changes", "technical_status": "Complete", "stats_available": 1, "total_rows": 0}]
		)
		self.assertEqual(empty["aggregate_stats_complete"], 1)
		self.assertEqual(empty["known_total_rows"], 0)
		failed = scheduler_aggregate(
			[{"dealer": "D1", "outcome": "Failed", "technical_status": "Failed", "stats_available": 0}]
		)
		self.assertEqual(failed["aggregate_stats_complete"], 0)
		self.assertEqual(failed["dealers_with_unknown_stats"], 1)
		mixed = scheduler_aggregate(
			[
				{
					"dealer": "D1",
					"outcome": "Partial Success",
					"technical_status": "Complete",
					"stats_available": 1,
					"total_rows": 5,
					"created": 0,
					"skipped": 4,
					"rejected": 1,
				},
				{"dealer": "D2", "outcome": "Failed", "technical_status": "Failed", "stats_available": 0},
			]
		)
		self.assertEqual(mixed["dealers_with_known_stats"], 1)
		self.assertEqual(mixed["dealers_with_unknown_stats"], 1)
		self.assertEqual(mixed["aggregate_stats_complete"], 0)
		self.assertEqual(mixed["known_total_rows"], 5)
		self.assertEqual(mixed["known_skipped"], 4)
		self.assertEqual(mixed["known_rejected"], 1)

	def test_rel_004_persists_scheduler_aggregate(self):
		reset_store()
		from autods_principal.dealer_mgt import sync
		from autods_principal.test_sync_reporting import _install_frappe_stub

		frappe = _install_frappe_stub()
		docs = {
			"CONN-1": types.SimpleNamespace(
				dealer="D1",
				pull_export=Mock(
					return_value={
						"dealer": "D1",
						"connection": "CONN-1",
						"outcome": "Partial Success",
						"technical_status": "Complete",
						"stats_available": 1,
						"created": 0,
						"updated": 0,
						"skipped": 4,
						"cancelled": 0,
						"rejected": 1,
						"conflicts": 0,
						"unprocessed": 0,
						"warnings": 0,
						"total_rows": 5,
						"execution_id": "exec-1",
						"sync_log": "DSL-TEST-0001",
					}
				),
			)
		}
		original_get_doc = frappe.get_doc

		def get_doc(*args, **kwargs):
			if args and isinstance(args[0], dict):
				return original_get_doc(*args, **kwargs)
			if len(args) >= 2 and args[0] == "Dealer Connection":
				return docs[args[1]]
			return original_get_doc(*args, **kwargs)

		frappe.get_all = lambda *args, **kwargs: ["CONN-1"]
		frappe.get_doc = get_doc
		frappe.db.exists = lambda doctype, name=None: True
		sync.frappe = frappe
		summary = sync.pull_enabled_connections()
		self.assertTrue(summary.get("sync_run"))
		run = store().docs[("Dealer Sync Run", summary["sync_run"])]
		self.assertEqual(run._values["business_outcome"], "Partial Success")
		self.assertEqual(run._values["eligible_dealers"], 1)
		self.assertEqual(run._values["known_total_rows"], 5)
		self.assertEqual(len(run.dealers), 1)
		self.assertEqual(run.dealers[0]["sync_log"], "DSL-TEST-0001")
		self.assertEqual(summary["technical_status"], "Complete")

	def test_rel_007_failed_execution_keeps_log_reference(self):
		reset_store()
		from autods_principal.dealer_mgt.import_run import run_logged_import
		from autods_principal.dealer_mgt.sync_result import ImportInterrupted, SyncExecutionError
		from autods_principal.dealer_mgt import autods_apply
		from autods_principal.dealer_mgt import sync
		from autods_principal.test_sync_reporting import _install_frappe_stub

		frappe = _install_frappe_stub()
		with self.assertRaises(SyncExecutionError) as raised:
			run_logged_import(
				dealer=DEALER,
				payload={"site_identifier": "wrong.example", "deliveries": [], "claims": []},
				direction="Pull",
				document_type="Dealer Connection",
				local_name="CONN-1",
				connection="CONN-1",
				trigger_type="Scheduled Pull",
			)
		failed = raised.exception.result
		self.assertTrue(failed.get("execution_id"))
		self.assertTrue(failed.get("sync_log"))
		self.assertEqual(store().count("Dealer Sync Log"), 1)

		def fail_pull():
			frappe.flags.autods_sync_result = failed
			raise Exception("retrieval failed")

		docs = {"CONN-1": types.SimpleNamespace(dealer=DEALER, pull_export=Mock(side_effect=fail_pull))}
		original_get_doc = frappe.get_doc

		def get_doc(*args, **kwargs):
			if args and isinstance(args[0], dict):
				return original_get_doc(*args, **kwargs)
			if len(args) >= 2 and args[0] == "Dealer Connection":
				return docs[args[1]]
			return original_get_doc(*args, **kwargs)

		frappe.get_all = lambda *args, **kwargs: ["CONN-1"]
		frappe.get_doc = get_doc
		sync.frappe = frappe
		summary = sync.pull_enabled_connections()
		self.assertEqual(summary["dealers"][0]["sync_log"], failed["sync_log"])
		self.assertEqual(summary["dealers"][0]["execution_id"], failed["execution_id"])
		self.assertEqual(store().count("Dealer Sync Log"), 1)

		with patch.object(autods_apply, "_accept_delivery", side_effect=RuntimeError("boom")):
			with self.assertRaises(ImportInterrupted) as interrupted:
				run_logged_import(
					dealer=DEALER,
					payload={
						"site_identifier": SITE,
						"deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A)],
						"claims": [],
					},
					direction="Pull",
					document_type="Dealer Connection",
					local_name="CONN-1",
					trigger_type="Manual Pull",
				)
		self.assertTrue(interrupted.exception.result.get("execution_id"))
		self.assertTrue(interrupted.exception.result.get("sync_log"))
		self.assertEqual(interrupted.exception.result.get("created"), 0)
		self.assertEqual(store().count("Dealer Sync Log"), 2)


class TestRel008ToRel011Metadata(unittest.TestCase):
	def setUp(self):
		reset_store()

	def test_rel_008_structured_failure_and_empty_export(self):
		from autods_principal.dealer_mgt.import_run import run_logged_import
		from autods_principal.dealer_mgt.sync_log import persist_import_failure

		persist_import_failure(
			direction="Pull",
			dealer=DEALER,
			document_type="Dealer Connection",
			local_name="CONN-1",
			message="The AutoDS request exceeded the time limit.",
			execution_id="exec-timeout",
			trigger_type="Manual Pull",
			reason_code=REASON_REMOTE_TIMEOUT,
		)
		log = [doc for (dt, _n), doc in store().docs.items() if dt == "Dealer Sync Log"][0]
		self.assertEqual(log._values.get("structured_result"), 1)
		self.assertEqual(log._values.get("stats_available"), 0)
		self.assertEqual(log._values.get("business_outcome"), "Failed")
		self.assertEqual(log._values.get("failure_reason_code"), REASON_REMOTE_TIMEOUT)
		legacy = FakeDoc(
			store(),
			{
				"doctype": "Dealer Sync Log",
				"name": "DSL-LEGACY",
				"structured_result": 0,
				"stats_available": 0,
				"outcome": "Success",
			},
		)
		store().docs[("Dealer Sync Log", "DSL-LEGACY")] = legacy
		self.assertEqual(legacy._values["structured_result"], 0)
		empty = run_logged_import(
			dealer=DEALER,
			payload={"site_identifier": SITE, "deliveries": [], "claims": []},
			direction="Pull",
			document_type="Dealer Connection",
			local_name="CONN-1",
			trigger_type="Manual Pull",
		)
		empty_log = reload_log(empty["sync_log"])
		self.assertEqual(empty["outcome"], "No Changes")
		self.assertEqual(empty_log._values["structured_result"], 1)
		self.assertEqual(empty_log._values["stats_available"], 1)
		self.assertEqual(empty_log._values["total_rows"], 0)

	def test_rel_009_reason_codes_persist(self):
		from autods_principal.dealer_mgt.sync_log import persist_import_failure
		from autods_principal.dealer_mgt.import_run import run_logged_import
		from autods_principal.dealer_mgt.sync_result import SyncExecutionError

		persist_import_failure(
			direction="Pull",
			dealer=DEALER,
			document_type="Dealer Connection",
			local_name="CONN-1",
			message="The AutoDS request exceeded the time limit.",
			execution_id="exec-timeout",
			reason_code=REASON_REMOTE_TIMEOUT,
		)
		timeout_log = [doc for (dt, _n), doc in store().docs.items() if dt == "Dealer Sync Log"][0]
		self.assertEqual(timeout_log._values["failure_reason_code"], REASON_REMOTE_TIMEOUT)
		with self.assertRaises(SyncExecutionError):
			run_logged_import(
				dealer=DEALER,
				payload={"site_identifier": SITE, "deliveries": "bad", "claims": []},
				direction="Pull",
				document_type="Dealer Connection",
				local_name="CONN-1",
			)
		contract_logs = [
			doc
			for (dt, _n), doc in store().docs.items()
			if dt == "Dealer Sync Log" and doc._values.get("execution_id") != "exec-timeout"
		]
		self.assertTrue(contract_logs)
		self.assertTrue(contract_logs[0]._values.get("failure_reason_code"))
		from autods_principal.dealer_mgt import autods_apply
		from autods_principal.dealer_mgt.sync_result import ImportInterrupted

		with patch.object(autods_apply, "_accept_delivery", side_effect=RuntimeError("boom")):
			with self.assertRaises(ImportInterrupted):
				run_logged_import(
					dealer=DEALER,
					payload={
						"site_identifier": SITE,
						"deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A)],
						"claims": [],
					},
					direction="Pull",
					document_type="Dealer Connection",
					local_name="CONN-1",
				)
		unexpected = [
			doc
			for (dt, _n), doc in store().docs.items()
			if dt == "Dealer Sync Log" and doc._values.get("failure_reason_code") == REASON_UNEXPECTED_IMPORT_ERROR
		]
		self.assertTrue(unexpected)

	def test_rel_010_file_import_and_triggers(self):
		from autods_principal.dealer_mgt.autods_apply import apply_export, apply_rows
		from autods_principal.dealer_mgt.import_run import run_logged_import
		from autods_principal.dealer_mgt.sync_result import ImportInterrupted
		from autods_principal.dealer_mgt import autods_apply

		payload = {
			"site_identifier": SITE,
			"deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A)],
			"claims": [],
		}
		result = apply_rows(DEALER, payload, allow_empty=False, idempotent=False, trigger_type="File Import")
		self.assertEqual(result["created"], 1)
		repeat = apply_rows(DEALER, payload, allow_empty=False, idempotent=False, trigger_type="File Import")
		self.assertEqual(repeat["rejected"], 1)
		export = FakeDoc(
			store(),
			{
				"doctype": "AutoDS Export",
				"name": "EXP-1",
				"dealer": DEALER,
				"payload_file": "/files/export.json",
				"exceptions": [],
			},
		)
		export.append = lambda field, values: export._values.setdefault(field, []).append(values)
		export.save = lambda: None
		store().docs[("AutoDS Export", "EXP-1")] = export
		with patch.object(autods_apply, "_read_payload", return_value=payload):
			applied = apply_export(export)
		self.assertEqual(applied["rejected"], 1)
		self.assertEqual(applied["trigger_type"], "File Import")
		file_logs = [
			doc
			for (dt, _n), doc in store().docs.items()
			if dt == "Dealer Sync Log" and doc._values.get("trigger_type") == "File Import"
		]
		self.assertTrue(file_logs)
		self.assertEqual(len(file_logs[0].results), 1)
		inbound = run_logged_import(
			dealer=DEALER,
			payload=payload,
			direction="In",
			document_type="AutoDS Export",
			local_name="SITE",
			trigger_type="Inbound Export",
		)
		self.assertEqual(inbound["trigger_type"], "Inbound Export")
		self.assertEqual(reload_log(inbound["sync_log"])._values["trigger_type"], "Inbound Export")
		with patch.object(autods_apply, "_accept_delivery", side_effect=RuntimeError("file boom")):
			with self.assertRaises(ImportInterrupted):
				run_logged_import(
					dealer=DEALER,
					payload={
						"site_identifier": SITE,
						"deliveries": [delivery_row("VDN-TEST-0009", CHASSIS_C)],
						"claims": [],
					},
					direction="In",
					document_type="AutoDS Export",
					local_name="EXP-1",
					trigger_type="File Import",
				)
		interrupted = [
			doc
			for (dt, _n), doc in store().docs.items()
			if dt == "Dealer Sync Log" and doc._values.get("technical_status") == "Failed"
		]
		self.assertTrue(interrupted)

	def test_rel_011_timing_includes_retrieval(self):
		from autods_principal.dealers.doctype.dealer_connection import dealer_connection
		from autods_principal.test_sync_reporting import _install_frappe_stub

		reset_store()
		frappe = _install_frappe_stub()
		dealer_connection.frappe = frappe
		from autods_principal.dealer_mgt.import_run import run_logged_import

		dealer_connection.run_logged_import = run_logged_import
		dealer_connection.persist_import_failure = __import__(
			"autods_principal.dealer_mgt.sync_log", fromlist=["persist_import_failure"]
		).persist_import_failure

		class Conn:
			dealer = DEALER
			name = "CONN-1"
			enabled = 1
			autods_url = "https://dealer.example"

			def check_permission(self, perm):
				return True

			def connection_payload(self):
				return {
					"autods_url": "https://dealer.example",
					"api_key": "k",
					"api_secret": "s",
					"credential_destination": "https://dealer.example",
				}

			pull_export = dealer_connection.DealerConnection.pull_export

		def delayed_fetch(payload):
			time.sleep(0.05)
			return {"site_identifier": SITE, "deliveries": [], "claims": []}

		dealer_connection.fetch_export = delayed_fetch
		dealer_connection.credentials_bound_to = lambda *args, **kwargs: True
		result = Conn().pull_export()
		self.assertGreaterEqual(result["duration"], 0.05)
		self.assertEqual(result["execution_id"], reload_log(result["sync_log"])._values["execution_id"])

		def timeout_fetch(payload):
			time.sleep(0.05)
			raise PrincipalError("The AutoDS request exceeded the time limit.", "timeout")

		dealer_connection.fetch_export = timeout_fetch
		with self.assertRaises(Exception):
			Conn().pull_export()
		failed = [doc for (dt, _n), doc in store().docs.items() if dt == "Dealer Sync Log"][-1]
		self.assertTrue(failed._values.get("execution_id"))
		self.assertTrue(failed._values.get("started_at"))
		self.assertTrue(failed._values.get("completed_at"))
		self.assertGreaterEqual(failed._values.get("duration") or 0, 0.05)
		self.assertEqual(failed._values.get("failure_reason_code"), REASON_REMOTE_TIMEOUT)


class TestFocusedAcceptanceScenario(unittest.TestCase):
	def setUp(self):
		reset_store()

	def test_live_acceptance_repeat_and_scheduler(self):
		from autods_principal.dealer_mgt.autods_apply import apply_rows
		from autods_principal.dealer_mgt.import_run import run_logged_import
		from autods_principal.dealer_mgt import sync
		from autods_principal.test_sync_reporting import _install_frappe_stub

		apply_rows(
			DEALER,
			{
				"site_identifier": SITE,
				"deliveries": [
					delivery_row("VDN-TEST-0001", CHASSIS_A),
					delivery_row("VDN-TEST-0002", CHASSIS_B),
				],
				"claims": [
					claim_row("WC-TEST-0001", CHASSIS_A),
					claim_row("WC-TEST-0002", CHASSIS_B),
				],
			},
			allow_empty=True,
		)
		ids = {
			(dt, name): doc._values.get("modified")
			for (dt, name), doc in store().docs.items()
			if dt in ("Retail Delivery Report", "Network Warranty Claim")
		}
		first = run_logged_import(
			dealer=DEALER,
			payload=five_row_export(),
			direction="Pull",
			document_type="Dealer Connection",
			local_name="CONN-1",
			connection="CONN-1",
			trigger_type="Manual Pull",
		)
		second = run_logged_import(
			dealer=DEALER,
			payload=five_row_export(),
			direction="Pull",
			document_type="Dealer Connection",
			local_name="CONN-1",
			connection="CONN-1",
			trigger_type="Manual Pull",
		)
		for result in (first, second):
			self.assertEqual(result["outcome"], "Partial Success")
			self.assertEqual(result["technical_status"], "Complete")
			self.assertEqual(result["structured_result"], 1)
			self.assertEqual(result["stats_available"], 1)
			self.assertEqual(result["total_rows"], 5)
			self.assertEqual(result["created"], 0)
			self.assertEqual(result["skipped"], 4)
			self.assertEqual(result["rejected"], 1)
			self.assertEqual(result["accepted"], 4)
			self.assertEqual(len(result["results"]), 5)
			self.assertEqual(len(reload_log(result["sync_log"]).results), 5)
		self.assertEqual(store().count("Dealer Sync Log"), 2)
		self.assertEqual(store().count("Retail Delivery Report") + store().count("Network Warranty Claim"), 4)
		for key, modified in ids.items():
			self.assertEqual(store().docs[key]._values.get("modified"), modified)

		frappe = _install_frappe_stub()
		scheduled = run_logged_import(
			dealer=DEALER,
			payload=five_row_export(),
			direction="Pull",
			document_type="Dealer Connection",
			local_name="CONN-1",
			connection="CONN-1",
			trigger_type="Scheduled Pull",
		)
		docs = {"CONN-1": types.SimpleNamespace(dealer=DEALER, pull_export=Mock(return_value=scheduled))}
		original_get_doc = frappe.get_doc

		def get_doc(*args, **kwargs):
			if args and isinstance(args[0], dict):
				return original_get_doc(*args, **kwargs)
			if len(args) >= 2 and args[0] == "Dealer Connection":
				return docs[args[1]]
			return original_get_doc(*args, **kwargs)

		frappe.get_all = lambda *args, **kwargs: ["CONN-1"]
		frappe.get_doc = get_doc
		sync.frappe = frappe
		summary = sync.pull_enabled_connections()
		self.assertEqual(summary["outcome"], "Partial Success")
		self.assertEqual(summary["partial_dealers"], 1)
		self.assertEqual(summary["known_skipped"], 4)
		self.assertEqual(summary["dealers"][0]["sync_log"], scheduled["sync_log"])
		self.assertEqual(len(reload_log(scheduled["sync_log"]).results), 5)
		self.assertTrue(summary.get("sync_run"))


if __name__ == "__main__":
	unittest.main()
