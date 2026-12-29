# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""REL-012 source_docstatus reporting checks. Fixtures are synthetic."""

from __future__ import annotations

import json
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from autods_principal.autods_contract import (
	inspect_export_payload,
	map_claim,
	map_delivery,
	normalize_source_docstatus,
)
from autods_principal.dealer_mgt.sync_result import (
	REASON_ALREADY_IMPORTED,
	REASON_MISSING_DELIVERY_DEPENDENCY,
	REASON_MISSING_MAKE,
	REASON_SOURCE_CANCELLED,
	mark_uncommitted_as_unprocessed,
	row_result,
)
from autods_principal.rules import PrincipalError
import autods_principal.test_sync_reporting as reporting
from autods_principal.test_sync_reporting import (
	CHASSIS_A,
	CHASSIS_B,
	CHASSIS_C,
	DEALER,
	SITE,
	claim_row,
	delivery_row,
	five_row_export,
	reset_store,
)

ROOT = Path(__file__).resolve().parent


def store():
	return reporting.STORE


def reload_log(name):
	return reporting.STORE.docs[("Dealer Sync Log", name)]


def seed_existing_four():
	from autods_principal.dealer_mgt.autods_apply import apply_rows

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
	return {
		(dt, name): (doc.name, doc._values.get("modified"))
		for (dt, name), doc in store().docs.items()
		if dt in ("Retail Delivery Report", "Network Warranty Claim")
	}


def persist_repeat_five():
	from autods_principal.dealer_mgt.import_run import run_logged_import

	ids = seed_existing_four()
	result = run_logged_import(
		dealer=DEALER,
		payload=five_row_export(),
		direction="Pull",
		document_type="Dealer Connection",
		local_name="CONN-1",
		connection="CONN-1",
		trigger_type="Manual Pull",
	)
	return result, ids


def assert_known_status(test, row, expected):
	test.assertEqual(row.get("source_docstatus"), expected)
	test.assertEqual(row.get("source_docstatus_known"), 1)


class TestNormalizeSourceDocstatus(unittest.TestCase):
	def test_rel_012_t09_numeric_strings_match_contract_values(self):
		self.assertEqual(normalize_source_docstatus(0), 0)
		self.assertEqual(normalize_source_docstatus(1), 1)
		self.assertEqual(normalize_source_docstatus(2), 2)
		self.assertEqual(normalize_source_docstatus("0"), 0)
		self.assertEqual(normalize_source_docstatus("1"), 1)
		self.assertEqual(normalize_source_docstatus(" 2 "), 2)
		mapped = map_delivery(delivery_row("VDN-TEST-0001", CHASSIS_A, docstatus="1"))
		self.assertFalse(mapped["cancelled"])
		self.assertTrue(map_delivery(delivery_row("VDN-TEST-0001", CHASSIS_A, docstatus="2"))["cancelled"])

	def test_rel_012_t10_missing_and_invalid_stay_unknown(self):
		for value in (None, "", " ", True, False, 3, -1, 1.0, "1.0", "01", "abc"):
			self.assertIsNone(normalize_source_docstatus(value), value)
		missing = delivery_row("VDN-TEST-0001", CHASSIS_A)
		missing.pop("docstatus")
		with self.assertRaises(PrincipalError):
			map_delivery(missing)
		with self.assertRaises(PrincipalError):
			map_claim(claim_row("WC-TEST-0001", CHASSIS_A, docstatus="abc"))
		inspect_export_payload(
			{"site_identifier": SITE, "deliveries": [missing], "claims": []},
			dealer_site=SITE,
		)
		unknown = row_result(
			row_number=1,
			source_doctype="Vehicle Delivery Note",
			source_reference="VDN-TEST-0001",
			operation="rejected",
			reason_code="INVALID_SOURCE_DOCSTATUS",
			message="docstatus is required.",
			source_docstatus=None,
		)
		self.assertIsNone(unknown["source_docstatus"])
		self.assertEqual(unknown["source_docstatus_known"], 0)
		draft = row_result(
			row_number=1,
			source_doctype="Vehicle Delivery Note",
			source_reference="VDN-TEST-0001",
			operation="rejected",
			reason_code="INVALID_SOURCE_DOCSTATUS",
			message="Only a submitted Vehicle Delivery Note is a network fact.",
			source_docstatus=0,
		)
		self.assertEqual(draft["source_docstatus"], 0)
		self.assertEqual(draft["source_docstatus_known"], 1)


class TestRel012ApplyAndPersist(unittest.TestCase):
	def setUp(self):
		reset_store()

	def test_rel_012_focused_five_row_acceptance(self):
		result, ids = persist_repeat_five()
		self.assertEqual(result["outcome"], "Partial Success")
		self.assertEqual(result["technical_status"], "Complete")
		self.assertEqual(result["total_rows"], 5)
		self.assertEqual(result["created"], 0)
		self.assertEqual(result["updated"], 0)
		self.assertEqual(result["skipped"], 4)
		self.assertEqual(result["rejected"], 1)
		self.assertEqual(result["cancelled"], 0)
		self.assertEqual(result["conflicts"], 0)
		self.assertEqual(result["unprocessed"], 0)
		self.assertEqual(result["warnings"], 0)
		self.assertEqual(result["accepted"], 4)
		self.assertEqual(len(result["results"]), 5)
		for row in result["results"]:
			assert_known_status(self, row, 1)
		rejected = [row for row in result["results"] if row["operation"] == "rejected"]
		self.assertEqual(len(rejected), 1)
		self.assertEqual(rejected[0]["reason_code"], REASON_MISSING_DELIVERY_DEPENDENCY)
		log = reload_log(result["sync_log"])
		self.assertEqual(len(log.results), 5)
		for row in log.results:
			self.assertEqual(row.get("source_docstatus"), 1)
			self.assertEqual(row.get("source_docstatus_known"), 1)
		persisted_rejected = [row for row in log.results if row["operation"] == "Rejected"][0]
		self.assertEqual(persisted_rejected["reason_code"], REASON_MISSING_DELIVERY_DEPENDENCY)
		self.assertEqual(persisted_rejected["source_docstatus"], 1)
		self.assertNotEqual(persisted_rejected["source_docstatus"], 0)
		for key, (name, modified) in ids.items():
			self.assertEqual(store().docs[key].name, name)
			self.assertEqual(store().docs[key]._values.get("modified"), modified)

	def test_rel_012_t01_skipped_submitted_delivery(self):
		from autods_principal.dealer_mgt.autods_apply import apply_rows
		from autods_principal.dealer_mgt.import_run import run_logged_import

		apply_rows(
			DEALER,
			{"site_identifier": SITE, "deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A)], "claims": []},
			allow_empty=True,
		)
		result = run_logged_import(
			dealer=DEALER,
			payload={"site_identifier": SITE, "deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A)], "claims": []},
			direction="Pull",
			document_type="Dealer Connection",
			local_name="CONN-1",
			trigger_type="Manual Pull",
		)
		self.assertEqual(result["results"][0]["operation"], "skipped")
		self.assertEqual(result["results"][0]["reason_code"], REASON_ALREADY_IMPORTED)
		assert_known_status(self, result["results"][0], 1)
		persisted = reload_log(result["sync_log"]).results[0]
		self.assertEqual(persisted["source_docstatus"], 1)
		self.assertEqual(persisted["source_docstatus_known"], 1)

	def test_rel_012_t02_created_submitted_delivery(self):
		from autods_principal.dealer_mgt.import_run import run_logged_import

		result = run_logged_import(
			dealer=DEALER,
			payload={"site_identifier": SITE, "deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A)], "claims": []},
			direction="Pull",
			document_type="Dealer Connection",
			local_name="CONN-1",
			trigger_type="Manual Pull",
		)
		self.assertEqual(result["results"][0]["operation"], "created")
		assert_known_status(self, result["results"][0], 1)
		self.assertEqual(reload_log(result["sync_log"]).results[0]["source_docstatus"], 1)

	def test_rel_012_t03_rejected_submitted_claim_persists_one(self):
		result, _ids = persist_repeat_five()
		rejected = [row for row in result["results"] if row["operation"] == "rejected"][0]
		self.assertEqual(rejected["reason_code"], REASON_MISSING_DELIVERY_DEPENDENCY)
		assert_known_status(self, rejected, 1)
		reloaded = reload_log(result["sync_log"])
		persisted = [row for row in reloaded.results if row["operation"] == "Rejected"][0]
		self.assertEqual(persisted["source_docstatus"], 1)
		self.assertNotEqual(persisted["source_docstatus"], 0)
		self.assertEqual(persisted["source_docstatus_known"], 1)

	def test_rel_012_t04_master_data_rejection_keeps_submitted(self):
		from autods_principal.dealer_mgt.import_run import run_logged_import

		result = run_logged_import(
			dealer=DEALER,
			payload={
				"site_identifier": SITE,
				"deliveries": [delivery_row("VDN-TEST-0099", CHASSIS_A, make="NOPE")],
				"claims": [],
			},
			direction="Pull",
			document_type="Dealer Connection",
			local_name="CONN-1",
			trigger_type="Manual Pull",
		)
		self.assertEqual(result["rejected"], 1)
		self.assertEqual(result["results"][0]["reason_code"], REASON_MISSING_MAKE)
		assert_known_status(self, result["results"][0], 1)
		self.assertEqual(reload_log(result["sync_log"]).results[0]["source_docstatus"], 1)

	def test_rel_012_t05_cancelled_source_keeps_two(self):
		from autods_principal.dealer_mgt.autods_apply import apply_rows
		from autods_principal.dealer_mgt.import_run import run_logged_import

		apply_rows(
			DEALER,
			{"site_identifier": SITE, "deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A)], "claims": []},
			allow_empty=True,
		)
		result = run_logged_import(
			dealer=DEALER,
			payload={
				"site_identifier": SITE,
				"deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A, docstatus=2)],
				"claims": [],
			},
			direction="Pull",
			document_type="Dealer Connection",
			local_name="CONN-1",
			trigger_type="Manual Pull",
		)
		self.assertEqual(result["cancelled"], 1)
		self.assertEqual(result["results"][0]["operation"], "cancelled")
		self.assertEqual(result["results"][0]["reason_code"], REASON_SOURCE_CANCELLED)
		assert_known_status(self, result["results"][0], 2)
		self.assertEqual(reload_log(result["sync_log"]).results[0]["source_docstatus"], 2)

	def test_rel_012_t06_unprocessed_keeps_actual_status(self):
		from autods_principal.dealer_mgt import autods_apply
		from autods_principal.dealer_mgt.import_run import run_logged_import
		from autods_principal.dealer_mgt.sync_result import ImportInterrupted

		with patch.object(autods_apply, "_accept_delivery", side_effect=RuntimeError("synthetic interruption")):
			with self.assertRaises(ImportInterrupted) as raised:
				run_logged_import(
					dealer=DEALER,
					payload={
						"site_identifier": SITE,
						"deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A, docstatus=1)],
						"claims": [],
					},
					direction="Pull",
					document_type="Dealer Connection",
					local_name="CONN-1",
					trigger_type="Manual Pull",
					commit_on_failure=True,
				)
		partial = raised.exception.result
		self.assertEqual(partial["results"][0]["operation"], "unprocessed")
		assert_known_status(self, partial["results"][0], 1)
		log = [doc for (dt, _n), doc in store().docs.items() if dt == "Dealer Sync Log"][0]
		self.assertEqual(log.results[0]["operation"], "Unprocessed")
		self.assertEqual(log.results[0]["source_docstatus"], 1)
		self.assertEqual(log.results[0]["source_docstatus_known"], 1)

	def test_rel_012_t07_later_unprocessed_keep_own_status(self):
		from autods_principal.dealer_mgt import autods_apply
		from autods_principal.dealer_mgt.autods_apply import apply_rows
		from autods_principal.dealer_mgt.import_run import run_logged_import
		from autods_principal.dealer_mgt.sync_result import ImportInterrupted

		apply_rows(
			DEALER,
			{"site_identifier": SITE, "deliveries": [delivery_row("VDN-TEST-0002", CHASSIS_B)], "claims": []},
			allow_empty=True,
		)
		original = autods_apply._accept_delivery

		def boom(dealer_name, dealer, row, *, idempotent):
			if row.get("name") == "VDN-TEST-0001":
				raise RuntimeError("synthetic interruption")
			return original(dealer_name, dealer, row, idempotent=idempotent)

		with patch.object(autods_apply, "_accept_delivery", boom):
			with self.assertRaises(ImportInterrupted) as raised:
				run_logged_import(
					dealer=DEALER,
					payload={
						"site_identifier": SITE,
						"deliveries": [
							delivery_row("VDN-TEST-0001", CHASSIS_A, docstatus=1),
							delivery_row("VDN-TEST-0002", CHASSIS_B, docstatus=2),
						],
						"claims": [claim_row("WC-TEST-0003", CHASSIS_C, docstatus=1)],
					},
					direction="Pull",
					document_type="Dealer Connection",
					local_name="CONN-1",
					trigger_type="Manual Pull",
					commit_on_failure=True,
				)
		rows = raised.exception.result["results"]
		self.assertEqual([row["operation"] for row in rows], ["unprocessed", "unprocessed", "unprocessed"])
		self.assertEqual([row["source_docstatus"] for row in rows], [1, 2, 1])
		self.assertTrue(all(row["source_docstatus_known"] == 1 for row in rows))
		log = [doc for (dt, _n), doc in store().docs.items() if dt == "Dealer Sync Log"][-1]
		self.assertEqual([row["source_docstatus"] for row in log.results], [1, 2, 1])

	def test_rel_012_t08_rollback_rewrite_keeps_source_status(self):
		created = row_result(
			row_number=1,
			source_doctype="Vehicle Delivery Note",
			source_reference="VDN-TEST-0001",
			target_document="RDR-TEST-0001",
			operation="created",
			reason_code="CREATED",
			message="created",
			source_docstatus=1,
		)
		rewritten = mark_uncommitted_as_unprocessed([created])
		self.assertEqual(rewritten[0]["operation"], "unprocessed")
		self.assertEqual(rewritten[0]["source_docstatus"], 1)
		self.assertEqual(rewritten[0]["source_docstatus_known"], 1)
		from autods_principal.dealer_mgt import autods_apply
		from autods_principal.dealer_mgt.import_run import run_logged_import
		from autods_principal.dealer_mgt.sync_result import ImportInterrupted

		with patch.object(autods_apply, "_accept_claim", side_effect=RuntimeError("synthetic interruption")):
			with self.assertRaises(ImportInterrupted):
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
					trigger_type="Manual Pull",
					commit_on_failure=True,
				)
		log = [doc for (dt, _n), doc in store().docs.items() if dt == "Dealer Sync Log"][0]
		self.assertEqual(store().count("Retail Delivery Report"), 0)
		self.assertEqual(log.results[0]["operation"], "Unprocessed")
		self.assertEqual(log.results[0]["source_docstatus"], 1)
		self.assertEqual(log.results[1]["source_docstatus"], 1)

	def test_rel_012_t09_numeric_string_row_reports_submitted(self):
		from autods_principal.dealer_mgt.import_run import run_logged_import

		result = run_logged_import(
			dealer=DEALER,
			payload={
				"site_identifier": SITE,
				"deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A, docstatus="1")],
				"claims": [],
			},
			direction="Pull",
			document_type="Dealer Connection",
			local_name="CONN-1",
			trigger_type="Manual Pull",
		)
		self.assertEqual(result["created"], 1)
		assert_known_status(self, result["results"][0], 1)
		self.assertEqual(reload_log(result["sync_log"]).results[0]["source_docstatus"], 1)

	def test_rel_012_t10_unknown_is_not_persisted_as_draft(self):
		from autods_principal.dealer_mgt.import_run import run_logged_import
		from autods_principal.dealer_mgt.sync_log import persist_import_execution
		from autods_principal.dealer_mgt.sync_result import build_import_result

		missing = delivery_row("VDN-TEST-0001", CHASSIS_A)
		missing.pop("docstatus")
		result = run_logged_import(
			dealer=DEALER,
			payload={"site_identifier": SITE, "deliveries": [missing], "claims": []},
			direction="Pull",
			document_type="Dealer Connection",
			local_name="CONN-1",
			trigger_type="Manual Pull",
		)
		self.assertEqual(result["rejected"], 1)
		self.assertIsNone(result["results"][0]["source_docstatus"])
		self.assertEqual(result["results"][0]["source_docstatus_known"], 0)
		persisted = reload_log(result["sync_log"]).results[0]
		self.assertEqual(persisted["source_docstatus_known"], 0)
		self.assertNotEqual(persisted.get("source_docstatus_known"), 1)

		draft = run_logged_import(
			dealer=DEALER,
			payload={
				"site_identifier": SITE,
				"deliveries": [delivery_row("VDN-TEST-0008", CHASSIS_B, docstatus=0)],
				"claims": [],
			},
			direction="Pull",
			document_type="Dealer Connection",
			local_name="CONN-1",
			trigger_type="Manual Pull",
		)
		self.assertEqual(draft["rejected"], 1)
		assert_known_status(self, draft["results"][0], 0)
		self.assertEqual(reload_log(draft["sync_log"]).results[0]["source_docstatus"], 0)
		self.assertEqual(reload_log(draft["sync_log"]).results[0]["source_docstatus_known"], 1)

		unknown_payload = build_import_result(
			results=[
				row_result(
					row_number=1,
					source_doctype="Warranty Claim",
					source_reference="WC-TEST-0003",
					operation="rejected",
					reason_code=REASON_MISSING_DELIVERY_DEPENDENCY,
					message="missing",
				)
			],
			execution_id="exec-unknown",
		)
		name = persist_import_execution(
			unknown_payload,
			direction="Pull",
			dealer=DEALER,
			document_type="Dealer Connection",
			local_name="CONN-1",
			trigger_type="Manual Pull",
		)
		unknown_row = reload_log(name).results[0]
		self.assertEqual(unknown_row["source_docstatus_known"], 0)
		self.assertIsNone(unknown_payload["results"][0]["source_docstatus"])

	def test_rel_012_t12_scheduler_log_keeps_source_status(self):
		from autods_principal.dealer_mgt import sync
		from autods_principal.dealer_mgt.import_run import run_logged_import
		from autods_principal.test_sync_reporting import _install_frappe_stub

		seed_existing_four()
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
		self.assertEqual(summary["known_skipped"], 4)
		self.assertEqual(summary["known_rejected"], 1)
		self.assertEqual(scheduled["trigger_type"], "Scheduled Pull")
		log = reload_log(scheduled["sync_log"])
		self.assertEqual(log._values["trigger_type"], "Scheduled Pull")
		self.assertEqual(len(log.results), 5)
		self.assertTrue(all(row.get("source_docstatus") == 1 for row in log.results))
		self.assertTrue(all(row.get("source_docstatus_known") == 1 for row in log.results))
		rejected = [row for row in log.results if row["operation"] == "Rejected"][0]
		self.assertEqual(rejected["reason_code"], REASON_MISSING_DELIVERY_DEPENDENCY)

	def test_rel_012_t13_counters_and_duplicate_prevention_unchanged(self):
		from autods_principal.dealer_mgt.import_run import run_logged_import

		first, ids = persist_repeat_five()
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
			self.assertEqual(result["created"], 0)
			self.assertEqual(result["updated"], 0)
			self.assertEqual(result["skipped"], 4)
			self.assertEqual(result["rejected"], 1)
			self.assertEqual(result["cancelled"], 0)
			self.assertEqual(result["conflicts"], 0)
			self.assertEqual(result["unprocessed"], 0)
			self.assertEqual(result["accepted"], 4)
			self.assertEqual(result["results"][4]["reason_code"], REASON_MISSING_DELIVERY_DEPENDENCY)
			self.assertTrue(all(row.get("target_document") for row in result["results"][:4]))
		self.assertEqual(store().count("Retail Delivery Report") + store().count("Network Warranty Claim"), 4)
		self.assertNotEqual(first["execution_id"], second["execution_id"])
		for key, (name, modified) in ids.items():
			self.assertEqual(store().docs[key].name, name)
			self.assertEqual(store().docs[key]._values.get("modified"), modified)

	def test_rel_012_desk_and_schema_distinguish_unknown(self):
		payload = json.loads(
			(ROOT / "dealers" / "doctype" / "dealer_sync_result" / "dealer_sync_result.json").read_text()
		)
		fields = {field["fieldname"]: field for field in payload["fields"]}
		self.assertEqual(fields["source_docstatus"]["fieldtype"], "Int")
		self.assertEqual(fields["source_docstatus_known"]["fieldtype"], "Check")
		self.assertEqual(fields["source_docstatus_known"]["default"], "0")
		js = (ROOT / "dealers" / "doctype" / "dealer_sync_log" / "dealer_sync_log.js").read_text()
		self.assertIn("Unknown", js)
		self.assertIn("Draft", js)
		self.assertIn("Submitted", js)
		self.assertIn("Cancelled", js)
		self.assertIn("source_docstatus_known", js)
		patches = list((ROOT / "patches").glob("*.py"))
		for path in patches:
			text = path.read_text()
			self.assertNotIn("source_docstatus_known", text)


if __name__ == "__main__":
	unittest.main()
