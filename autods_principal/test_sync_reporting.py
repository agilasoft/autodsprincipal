# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Mocked synchronization reporting checks. Fixtures are synthetic."""

from __future__ import annotations

import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from autods_principal.dealer_mgt.sync_result import (
	MISSING_DELIVERY_MESSAGE,
	REASON_ALREADY_IMPORTED,
	REASON_CREATED,
	REASON_MISSING_DELIVERY_DEPENDENCY,
	REASON_MISSING_MAKE,
	advances_last_successful_sync,
	build_import_result,
	classify_outcome,
	counters_from_results,
	counters_reconcile,
	legacy_outcome,
	row_result,
	scheduler_aggregate,
)
from autods_principal.rules import PrincipalError

ROOT = Path(__file__).resolve().parent
SITE = "dealer.example"
DEALER = "D1"
MAKE = "EXM"
CHASSIS_A = "SYN-CHASSIS-A"
CHASSIS_B = "SYN-CHASSIS-B"
CHASSIS_C = "SYN-CHASSIS-C"


def delivery_row(name, chassis, **overrides):
	row = {
		"name": name,
		"docstatus": 1,
		"posting_date": "2026-12-20",
		"chassis_number": chassis,
		"vehicle_unit": chassis,
		"make": MAKE,
	}
	row.update(overrides)
	return row


def claim_row(name, chassis, **overrides):
	row = {
		"name": name,
		"docstatus": 1,
		"repair_order": "RO-" + name,
		"vehicle_unit": chassis,
		"vehicle_chassis_number": chassis,
		"failure_date": "2026-12-21",
		"odometer": "1200",
		"coverage": "Standard",
		"campaign": "",
		"failed_part_return": 0,
	}
	row.update(overrides)
	return row


def five_row_export():
	return {
		"site_identifier": SITE,
		"deliveries": [
			delivery_row("VDN-TEST-0001", CHASSIS_A),
			delivery_row("VDN-TEST-0002", CHASSIS_B),
		],
		"claims": [
			claim_row("WC-TEST-0001", CHASSIS_A),
			claim_row("WC-TEST-0002", CHASSIS_B),
			claim_row("WC-TEST-0003", CHASSIS_C),
		],
	}


class FakeDoc:
	def __init__(self, store, values):
		self._store = store
		self._values = dict(values)
		self.name = values.get("name")
		self.docstatus = int(values.get("docstatus") or 0)
		self.results = []
		self.dealers = []

	def __getattr__(self, item):
		if item in self._values:
			return self._values[item]
		raise AttributeError(item)

	def insert(self, ignore_permissions=False):
		doctype = self._values["doctype"]
		if not self.name:
			self._store.seq[doctype] = self._store.seq.get(doctype, 0) + 1
			prefix = {
				"Retail Delivery Report": "RDR-TEST-",
				"Network Warranty Claim": "NWC-TEST-",
				"Dealer Sync Log": "DSL-TEST-",
				"Dealer Sync Run": "DSRUN-TEST-",
			}.get(doctype, "DOC-")
			self.name = prefix + str(self._store.seq[doctype]).zfill(4)
			self._values["name"] = self.name
		self._values["modified"] = self._store.clock
		self._store.docs[(doctype, self.name)] = self
		self._store.inserted.append((doctype, self.name))
		return self

	def cancel(self):
		self.docstatus = 2
		self._values["docstatus"] = 2
		self._values["modified"] = self._store.clock

	def append(self, field, values):
		self._values.setdefault(field, []).append(values)
		if field == "results":
			self.results.append(values)
		elif field == "dealers":
			self.dealers = self._values[field]

	def get(self, key, default=None):
		return self._values.get(key, default)


class FakeDB:
	def __init__(self, store):
		self.store = store

	def exists(self, doctype, name=None):
		if doctype == "DocType":
			return True
		if isinstance(name, dict):
			return bool(self.get_value(doctype, name, "name"))
		return (doctype, name) in self.store.docs

	def get_value(self, doctype, filters, fieldname):
		for (dt, _name), doc in self.store.docs.items():
			if dt != doctype:
				continue
			if all(self._match(doc._values.get(key), value) for key, value in filters.items()):
				return doc._values.get(fieldname) if fieldname != "name" else doc.name
		return None

	def has_column(self, doctype, fieldname):
		if fieldname in ("results", "dealers"):
			return False
		return True

	def set_value(self, doctype, name, field, value, update_modified=True):
		doc = self.store.docs.get((doctype, name))
		if doc:
			doc._values[field] = value
			self.store.sync_stamps.append((name, field, value))

	def commit(self):
		if self.store.fail_commit:
			raise RuntimeError("synthetic commit failure")
		self.store.commits += 1
		self.store.snapshot()

	def rollback(self, save_point=None):
		if self.store.fail_rollback:
			raise RuntimeError("synthetic rollback failure")
		self.store.rollbacks += 1
		self.store.rollback_to_savepoint(save_point)

	def savepoint(self, name):
		self.store.savepoints[name] = self.store.capture()

	def release_savepoint(self, name):
		self.store.savepoints.pop(name, None)

	def sql(self, query):
		self.store.sql.append(query)

	def _match(self, actual, expected):
		if isinstance(expected, list) and expected and expected[0] == "<":
			return int(actual or 0) < expected[1]
		if isinstance(expected, list) and expected and expected[0] == "!=":
			return actual != expected[1]
		return actual == expected


class FakeStore:
	def __init__(self):
		self.docs = {}
		self.seq = {}
		self.clock = "2026-12-29 01:00:00"
		self.inserted = []
		self.commits = 0
		self.rollbacks = 0
		self.sql = []
		self.sync_stamps = []
		self.logs = []
		self.savepoint = None
		self.savepoints = {}
		self.fail_commit = False
		self.fail_rollback = False
		self._seed()

	def _seed(self):
		dealer = FakeDoc(
			self,
			{
				"doctype": "Network Dealer",
				"name": DEALER,
				"participation": "On AutoDS",
				"status": "Active",
				"site_identifier": SITE,
				"dealer_code": DEALER,
			},
		)
		self.docs[("Network Dealer", DEALER)] = dealer
		self.docs[("Make", MAKE)] = FakeDoc(self, {"doctype": "Make", "name": MAKE})
		self.docs[("Dealer Make Appointment", "APT-1")] = FakeDoc(
			self,
			{
				"doctype": "Dealer Make Appointment",
				"name": "APT-1",
				"dealer": DEALER,
				"make": MAKE,
				"start_date": "2026-01-01",
				"end_date": "2026-12-31",
			},
		)

	def capture(self):
		return {
			"docs": dict(self.docs),
			"inserted": list(self.inserted),
			"seq": dict(self.seq),
		}

	def restore(self, state):
		if not state:
			return
		self.docs = dict(state["docs"])
		self.inserted = list(state["inserted"])
		self.seq = dict(state["seq"])

	def snapshot(self):
		self.savepoint = self.capture()

	def rollback_to_savepoint(self, save_point=None):
		if save_point:
			self.restore(self.savepoints.get(save_point))
			return
		self.restore(self.savepoint)

	def count(self, doctype):
		return sum(1 for dt, _name in self.docs if dt == doctype)


STORE = FakeStore()


def _install_frappe_stub():
	global STORE
	frappe = sys.modules.get("frappe")
	if frappe is None or not getattr(frappe, "_autods_sync_stub", False):
		frappe = types.ModuleType("frappe")
		frappe._autods_sync_stub = True
		sys.modules["frappe"] = frappe
		sys.modules["frappe.model"] = types.ModuleType("frappe.model")
		document = types.ModuleType("frappe.model.document")

		class Document:
			def __init__(self, *args, **kwargs):
				pass

		document.Document = Document
		sys.modules["frappe.model.document"] = document
		frappe.model = sys.modules["frappe.model"]
		frappe.model.document = document

	def throw(message, exc=None):
		raise Exception(str(message))

	frappe.throw = throw
	frappe._ = lambda value: value
	frappe.whitelist = lambda *args, **kwargs: (lambda fn: fn)
	frappe.AuthenticationError = type("AuthenticationError", (Exception,), {})
	frappe.session = types.SimpleNamespace(user="Administrator")
	frappe.flags = types.SimpleNamespace(autods_sync_trigger="")
	frappe.utils = types.SimpleNamespace(now_datetime=lambda: STORE.clock, now=lambda: STORE.clock)
	frappe.get_roles = lambda user=None: ["System Manager"]
	frappe.log_error = lambda **kwargs: None
	frappe.db = FakeDB(STORE)

	def get_doc(*args, **kwargs):
		if args and isinstance(args[0], dict):
			return FakeDoc(STORE, args[0])
		if len(args) >= 2:
			return STORE.docs[(args[0], args[1])]
		if args and isinstance(args[0], str) and args[0] == "Network Dealer":
			return STORE.docs[("Network Dealer", DEALER)]
		raise Exception("missing doc")

	def get_all(doctype, filters=None, fields=None, pluck=None, limit_page_length=None):
		rows = []
		for (dt, name), doc in STORE.docs.items():
			if dt != doctype:
				continue
			values = dict(doc._values)
			values["name"] = doc.name
			if filters and not all(FakeDB(STORE)._match(values.get(key), value) for key, value in filters.items()):
				continue
			rows.append(values)
		if pluck:
			return [row.get(pluck) for row in rows]
		if fields:
			return [types.SimpleNamespace(**{field: row.get(field) for field in fields}) for row in rows]
		return rows

	def delete_doc(doctype, name, force=False, ignore_permissions=False):
		STORE.docs.pop((doctype, name), None)

	def get_meta(doctype):
		tables = {
			"Dealer Sync Log": {"results": "Dealer Sync Result"},
			"Dealer Sync Run": {"dealers": "Dealer Sync Run Dealer"},
		}

		class Meta:
			def get_field(self, fieldname):
				child = tables.get(doctype, {}).get(fieldname)
				if child:
					return types.SimpleNamespace(fieldtype="Table", options=child)
				if STORE.__dict__.get("missing_table_field") and fieldname == "results":
					return None
				return types.SimpleNamespace(fieldtype="Data", options="")

		return Meta()

	frappe.get_doc = get_doc
	frappe.get_all = get_all
	frappe.delete_doc = delete_doc
	frappe.get_meta = get_meta
	for module_name in (
		"autods_principal.dealer_mgt.lookup",
		"autods_principal.dealer_mgt.autods_apply",
		"autods_principal.dealer_mgt.sync_log",
		"autods_principal.dealer_mgt.import_run",
		"autods_principal.dealer_mgt.sync",
		"autods_principal.dealers.doctype.dealer_connection.dealer_connection",
		"autods_principal.dealer_mgt.autods_apply",
	):
		module = sys.modules.get(module_name)
		if module is not None:
			module.frappe = frappe
	return frappe


def reset_store():
	global STORE
	STORE = FakeStore()
	_install_frappe_stub()
	STORE.snapshot()


def apply(payload, **kwargs):
	reset_store()
	from autods_principal.dealer_mgt.autods_apply import apply_rows

	return apply_rows(DEALER, payload, allow_empty=True, idempotent=True, **kwargs)


class TestSyncResultHelpers(unittest.TestCase):
	def test_cnt_005_counters_reconcile(self):
		results = [
			row_result(row_number=1, source_doctype="Vehicle Delivery Note", source_reference="VDN-TEST-0001", operation="created", reason_code=REASON_CREATED, message="created"),
			row_result(row_number=2, source_doctype="Vehicle Delivery Note", source_reference="VDN-TEST-0002", operation="skipped", reason_code=REASON_ALREADY_IMPORTED, message="skipped"),
			row_result(row_number=3, source_doctype="Warranty Claim", source_reference="WC-TEST-0003", operation="rejected", reason_code=REASON_MISSING_DELIVERY_DEPENDENCY, message=MISSING_DELIVERY_MESSAGE),
		]
		counters = counters_from_results(results)
		self.assertTrue(counters_reconcile(counters))
		self.assertEqual(counters["accepted"], 2)
		self.assertEqual(counters["updated"], 0)
		self.assertEqual(classify_outcome(counters), "Partial Success")

	def test_legacy_accepted_includes_created_skipped_cancelled(self):
		results = [
			row_result(row_number=1, source_doctype="x", source_reference="a", operation="created", reason_code="CREATED", message=""),
			row_result(row_number=2, source_doctype="x", source_reference="b", operation="skipped", reason_code="ALREADY_IMPORTED", message=""),
			row_result(row_number=3, source_doctype="x", source_reference="c", operation="cancelled", reason_code="SOURCE_CANCELLED", message=""),
			row_result(row_number=4, source_doctype="x", source_reference="d", operation="rejected", reason_code="MISSING_MAKE", message=""),
		]
		counters = counters_from_results(results)
		self.assertEqual(counters["accepted"], 3)
		self.assertEqual(legacy_outcome("Partial Success"), "Failed")
		self.assertEqual(legacy_outcome("No Changes"), "Success")
		self.assertTrue(advances_last_successful_sync("Success"))
		self.assertTrue(advances_last_successful_sync("No Changes"))
		self.assertFalse(advances_last_successful_sync("Partial Success"))
		self.assertFalse(advances_last_successful_sync("Failed"))

	def test_empty_export_is_no_changes(self):
		result = build_import_result(results=[], site_identifier=SITE)
		self.assertEqual(result["total_rows"], 0)
		self.assertEqual(result["outcome"], "No Changes")
		self.assertEqual(result["updated"], 0)

	def test_unavailable_stats_are_not_invented(self):
		result = build_import_result(results=[], technical_status="Failed", stats_available=False)
		self.assertIsNone(result["total_rows"])
		self.assertEqual(result["outcome"], "Failed")
		self.assertEqual(result["stats_available"], 0)

	def test_scheduler_partial_when_one_dealer_fails(self):
		summary = scheduler_aggregate(
			[
				{"dealer": "D1", "outcome": "Success", "technical_status": "Complete", "stats_available": 1, "created": 1, "total_rows": 1},
				{"dealer": "D2", "outcome": "Failed", "technical_status": "Failed", "stats_available": 0},
			]
		)
		self.assertEqual(summary["outcome"], "Partial Success")
		self.assertEqual(summary["successful_dealers"], 1)
		self.assertEqual(summary["failed_dealers"], 1)
		self.assertEqual(summary["created"], 1)


class TestApplyRowsReporting(unittest.TestCase):
	def setUp(self):
		reset_store()

	def test_a_first_pull_partial_success(self):
		from autods_principal.dealer_mgt.autods_apply import apply_rows

		apply_rows(
			DEALER,
			{
				"site_identifier": SITE,
				"deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A)],
				"claims": [claim_row("WC-TEST-0001", CHASSIS_A)],
			},
			allow_empty=True,
		)
		self.assertEqual(STORE.count("Retail Delivery Report"), 1)
		self.assertEqual(STORE.count("Network Warranty Claim"), 1)
		before_ids = {
			name: STORE.docs[("Retail Delivery Report", name)]._values["modified"]
			for dt, name in STORE.docs
			if dt == "Retail Delivery Report"
		}
		result = apply_rows(DEALER, five_row_export(), allow_empty=True, execution_id="exec-a")
		self.assertEqual(result["outcome"], "Partial Success")
		self.assertEqual(result["total_rows"], 5)
		self.assertEqual(result["created"], 2)
		self.assertEqual(result["updated"], 0)
		self.assertEqual(result["skipped"], 2)
		self.assertEqual(result["cancelled"], 0)
		self.assertEqual(result["rejected"], 1)
		self.assertEqual(result["accepted"], 4)
		self.assertEqual(result["row_count"], 5)
		self.assertEqual(STORE.count("Retail Delivery Report"), 2)
		self.assertEqual(STORE.count("Network Warranty Claim"), 2)
		created = [row for row in result["results"] if row["operation"] == "created"]
		skipped = [row for row in result["results"] if row["operation"] == "skipped"]
		rejected = [row for row in result["results"] if row["operation"] == "rejected"]
		self.assertTrue(all(row["target_document"] for row in created))
		self.assertTrue(all(row["reason_code"] == REASON_ALREADY_IMPORTED for row in skipped))
		self.assertEqual(rejected[0]["reason_code"], REASON_MISSING_DELIVERY_DEPENDENCY)
		self.assertEqual(rejected[0]["message"], MISSING_DELIVERY_MESSAGE)
		self.assertEqual(result["execution_id"], "exec-a")
		for name, modified in before_ids.items():
			self.assertEqual(STORE.docs[("Retail Delivery Report", name)]._values["modified"], modified)

	def test_b_second_pull_skips_existing(self):
		from autods_principal.dealer_mgt.autods_apply import apply_rows

		apply_rows(DEALER, five_row_export(), allow_empty=True)
		ids = {
			(dt, name): doc._values.get("modified")
			for (dt, name), doc in STORE.docs.items()
			if dt in ("Retail Delivery Report", "Network Warranty Claim")
		}
		result = apply_rows(DEALER, five_row_export(), allow_empty=True)
		self.assertEqual(result["created"], 0)
		self.assertEqual(result["updated"], 0)
		self.assertEqual(result["skipped"], 4)
		self.assertEqual(result["rejected"], 1)
		self.assertEqual(result["outcome"], "Partial Success")
		self.assertEqual(STORE.count("Retail Delivery Report") + STORE.count("Network Warranty Claim"), 4)
		for key, modified in ids.items():
			self.assertEqual(STORE.docs[key]._values.get("modified"), modified)

	def test_e_all_already_imported_is_no_changes(self):
		from autods_principal.dealer_mgt.autods_apply import apply_rows

		payload = {
			"site_identifier": SITE,
			"deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A)],
			"claims": [claim_row("WC-TEST-0001", CHASSIS_A)],
		}
		apply_rows(DEALER, payload, allow_empty=True)
		result = apply_rows(DEALER, payload, allow_empty=True)
		self.assertEqual(result["outcome"], "No Changes")
		self.assertEqual(result["skipped"], 2)
		self.assertEqual(result["created"], 0)
		self.assertEqual(result["rejected"], 0)

	def test_d_all_rejected_is_failed(self):
		from autods_principal.dealer_mgt.autods_apply import apply_rows

		payload = {
			"site_identifier": SITE,
			"deliveries": [delivery_row("VDN-TEST-0099", CHASSIS_A, make="NOPE")],
			"claims": [claim_row("WC-TEST-0099", CHASSIS_C)],
		}
		result = apply_rows(DEALER, payload, allow_empty=True)
		self.assertEqual(result["outcome"], "Failed")
		self.assertEqual(result["rejected"], 2)
		self.assertEqual(result["created"], 0)
		self.assertEqual(STORE.count("Retail Delivery Report"), 0)
		codes = {row["reason_code"] for row in result["results"]}
		self.assertIn(REASON_MISSING_MAKE, codes)
		self.assertIn(REASON_MISSING_DELIVERY_DEPENDENCY, codes)

	def test_cnt_009_empty_export(self):
		from autods_principal.dealer_mgt.autods_apply import apply_rows

		result = apply_rows(DEALER, {"site_identifier": SITE, "deliveries": [], "claims": []}, allow_empty=True)
		self.assertEqual(result["total_rows"], 0)
		self.assertEqual(result["outcome"], "No Changes")

	def test_file_import_rejects_already_reported(self):
		from autods_principal.dealer_mgt.autods_apply import apply_rows

		payload = {
			"site_identifier": SITE,
			"deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A)],
			"claims": [],
		}
		apply_rows(DEALER, payload, allow_empty=True, idempotent=True)
		result = apply_rows(DEALER, payload, allow_empty=True, idempotent=False)
		self.assertEqual(result["rejected"], 1)
		self.assertEqual(result["skipped"], 0)
		self.assertEqual(result["results"][0]["reason_code"], "ALREADY_REPORTED")

	def test_draft_delivery_satisfies_claim_capture(self):
		from autods_principal.dealer_mgt.autods_apply import apply_rows

		result = apply_rows(
			DEALER,
			{
				"site_identifier": SITE,
				"deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A)],
				"claims": [claim_row("WC-TEST-0001", CHASSIS_A)],
			},
			allow_empty=True,
		)
		self.assertEqual(result["created"], 2)
		self.assertEqual(result["rejected"], 0)
		claim = [doc for (dt, _n), doc in STORE.docs.items() if dt == "Network Warranty Claim"][0]
		self.assertEqual(claim.docstatus, 0)

	def test_cancellation_counter(self):
		from autods_principal.dealer_mgt.autods_apply import apply_rows

		apply_rows(
			DEALER,
			{"site_identifier": SITE, "deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A)], "claims": []},
			allow_empty=True,
		)
		result = apply_rows(
			DEALER,
			{
				"site_identifier": SITE,
				"deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A, docstatus=2)],
				"claims": [],
			},
			allow_empty=True,
		)
		self.assertEqual(result["cancelled"], 1)
		self.assertEqual(result["results"][0]["previous_target_document"].startswith("RDR-TEST-"), True)

	def test_missing_appointment_and_date_codes(self):
		from autods_principal.dealer_mgt.autods_apply import apply_rows

		STORE.docs.pop(("Dealer Make Appointment", "APT-1"))
		result = apply_rows(
			DEALER,
			{"site_identifier": SITE, "deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A)], "claims": []},
			allow_empty=True,
		)
		self.assertEqual(result["results"][0]["reason_code"], "MISSING_DEALER_APPOINTMENT")
		reset_store()
		STORE.docs[("Dealer Make Appointment", "APT-1")]._values["end_date"] = "2026-01-02"
		result = apply_rows(
			DEALER,
			{"site_identifier": SITE, "deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A)], "claims": []},
			allow_empty=True,
		)
		self.assertEqual(result["results"][0]["reason_code"], "APPOINTMENT_DATE_NOT_COVERED")


class TestSchedulerAndLogging(unittest.TestCase):
	def test_scheduler_inspects_business_outcome(self):
		source = (ROOT / "dealer_mgt" / "sync.py").read_text(encoding="utf-8")
		self.assertIn("scheduler_aggregate", source)
		self.assertIn("result = doc.pull_export()", source)
		self.assertNotIn("write_sync_log", source)
		self.assertIn("persist_scheduler_run", source)
		self.assertIn("Scheduled Pull", source)

	def test_read_only_paths_do_not_write_results(self):
		for relative in (
			"dealer_mgt/export_retrieve.py",
			"dealer_mgt/export_preview.py",
		):
			source = (ROOT / relative).read_text(encoding="utf-8")
			self.assertNotIn("write_sync_log", source)
			self.assertNotIn("persist_import_execution", source)
			self.assertNotIn("Dealer Sync Result", source)
			self.assertNotIn("mark_successful_sync", source)

	def test_legacy_outcome_field_kept(self):
		payload = json.loads((ROOT / "dealers" / "doctype" / "dealer_sync_log" / "dealer_sync_log.json").read_text())
		fields = {field["fieldname"]: field for field in payload["fields"]}
		self.assertEqual(fields["outcome"]["options"], "Success\nFailed")
		self.assertIn("Partial Success", fields["business_outcome"]["options"])
		self.assertEqual(fields["results"]["options"], "Dealer Sync Result")

	def test_historical_unknown_indicator_exists(self):
		payload = json.loads((ROOT / "dealers" / "doctype" / "dealer_sync_log" / "dealer_sync_log.json").read_text())
		fields = {field["fieldname"] for field in payload["fields"]}
		self.assertIn("structured_result", fields)
		self.assertIn("stats_available", fields)
		js = (ROOT / "dealers" / "doctype" / "dealer_sync_log" / "dealer_sync_log.js").read_text()
		self.assertIn("Unknown", js)
		patch = (ROOT / "patches" / "mark_legacy_sync_log_stats.py").read_text()
		self.assertIn("structured_result = 0", patch)
		self.assertIn("IFNULL(execution_id, '') = ''", patch)

	def test_pull_ui_escapes_remote_values(self):
		js = (ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.js").read_text()
		self.assertIn("show_pull_export_result", js)
		self.assertIn("escape_html", js)
		self.assertNotIn("innerHTML = result", js)

	def test_hourly_frequency_unchanged(self):
		hooks = (ROOT / "hooks.py").read_text()
		self.assertIn('"hourly": ["autods_principal.dealer_mgt.sync.pull_enabled_connections"]', hooks)

	def test_scheduler_continues_after_one_dealer_failure(self):
		reset_store()
		frappe = _install_frappe_stub()
		from autods_principal.dealer_mgt import sync

		docs = {
			"CONN-1": types.SimpleNamespace(
				dealer="D1",
				pull_export=Mock(side_effect=Exception("dealer one failed")),
			),
			"CONN-2": types.SimpleNamespace(
				dealer="D2",
				pull_export=Mock(
					return_value={
						"dealer": "D2",
						"connection": "CONN-2",
						"outcome": "Success",
						"technical_status": "Complete",
						"stats_available": 1,
						"created": 1,
						"updated": 0,
						"skipped": 0,
						"cancelled": 0,
						"rejected": 0,
						"conflicts": 0,
						"unprocessed": 0,
						"warnings": 0,
						"total_rows": 1,
						"execution_id": "exec-2",
						"sync_log": "DSL-TEST-0002",
					}
				),
			),
		}
		frappe.db.exists = lambda doctype, name=None: True
		frappe.get_all = lambda *args, **kwargs: ["CONN-1", "CONN-2"]
		original_get_doc = frappe.get_doc

		def get_doc(*args, **kwargs):
			if args and isinstance(args[0], dict):
				return original_get_doc(*args, **kwargs)
			if len(args) >= 2 and args[0] == "Dealer Connection":
				return docs[args[1]]
			return original_get_doc(*args, **kwargs)

		frappe.get_doc = get_doc
		sync.frappe = frappe
		summary = sync.pull_enabled_connections()
		self.assertEqual(summary["eligible_dealers"], 2)
		self.assertEqual(summary["failed_dealers"], 1)
		self.assertEqual(summary["successful_dealers"], 1)
		self.assertEqual(summary["outcome"], "Partial Success")
		docs["CONN-2"].pull_export.assert_called_once()

	def test_g_read_only_methods_remain_non_mutating_in_source(self):
		source = (ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.py").read_text()
		retrieve = source.split("def get_remote_export", 1)[1].split("def pull_export", 1)[0]
		self.assertNotIn("run_logged_import", retrieve)
		self.assertNotIn("persist_import", retrieve)
		preview = source.split("def preview_remote_export", 1)[1].split("def get_remote_export", 1)[0]
		self.assertNotIn("run_logged_import", preview)


class TestLoggedImportPersistence(unittest.TestCase):
	def setUp(self):
		reset_store()

	def test_one_summary_and_row_results_are_persisted(self):
		from autods_principal.dealer_mgt.autods_apply import apply_rows
		from autods_principal.dealer_mgt.import_run import run_logged_import

		apply_rows(
			DEALER,
			{
				"site_identifier": SITE,
				"deliveries": [delivery_row("VDN-TEST-0001", CHASSIS_A)],
				"claims": [claim_row("WC-TEST-0001", CHASSIS_A)],
			},
			allow_empty=True,
		)
		result = run_logged_import(
			dealer=DEALER,
			payload=five_row_export(),
			direction="Pull",
			document_type="Dealer Connection",
			local_name="CONN-1",
			connection="CONN-1",
			trigger_type="Manual Pull",
		)
		self.assertEqual(result["outcome"], "Partial Success")
		self.assertTrue(result["sync_log"])
		self.assertEqual(STORE.count("Dealer Sync Log"), 1)
		log = STORE.docs[("Dealer Sync Log", result["sync_log"])]
		self.assertEqual(log._values["business_outcome"], "Partial Success")
		self.assertEqual(log._values["created_count"], 2)
		self.assertEqual(log._values["skipped_count"], 2)
		self.assertEqual(log._values["rejected_count"], 1)
		self.assertEqual(len(log.results), 5)
		self.assertEqual(log._values["execution_id"], result["execution_id"])
		self.assertEqual(STORE.sync_stamps, [])

	def test_success_advances_last_successful_sync(self):
		from autods_principal.dealer_mgt.import_run import run_logged_import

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
		self.assertTrue(STORE.sync_stamps)

	def test_secrets_are_redacted_in_persisted_log(self):
		from autods_principal.dealer_mgt.sync_log import persist_import_failure

		persist_import_failure(
			direction="Pull",
			dealer=DEALER,
			document_type="Dealer Connection",
			local_name="CONN-1",
			message="token retrieve-test-key:retrieve-test-secret failed",
			secrets=("retrieve-test-key", "retrieve-test-secret"),
			execution_id="exec-secret",
			trigger_type="Manual Pull",
		)
		log = [doc for (dt, _n), doc in STORE.docs.items() if dt == "Dealer Sync Log"][0]
		self.assertNotIn("retrieve-test-secret", log._values["message"])
		self.assertNotIn("retrieve-test-key", log._values["message"])

	def test_interrupted_import_does_not_keep_uncommitted_creates(self):
		from autods_principal.dealer_mgt.autods_apply import apply_rows
		from autods_principal.dealer_mgt.sync_result import ImportInterrupted

		original = apply_rows

		def boom(*args, **kwargs):
			raise ImportInterrupted(
				"synthetic interruption",
				{
					"results": [
						row_result(
							row_number=1,
							source_doctype="Vehicle Delivery Note",
							source_reference="VDN-TEST-0001",
							target_document="RDR-TEST-0001",
							operation="created",
							reason_code=REASON_CREATED,
							message="created",
						)
					],
					"stats_available": 1,
					"site_identifier": SITE,
				},
			)

		from autods_principal.dealer_mgt import import_run

		with patch.object(import_run, "apply_rows", boom):
			with self.assertRaises(ImportInterrupted):
				import_run.run_logged_import(
					dealer=DEALER,
					payload=five_row_export(),
					direction="Pull",
					document_type="Dealer Connection",
					local_name="CONN-1",
					trigger_type="Manual Pull",
					commit_on_failure=True,
				)
		self.assertGreaterEqual(STORE.rollbacks, 1)
		log = [doc for (dt, _n), doc in STORE.docs.items() if dt == "Dealer Sync Log"][0]
		self.assertEqual(log._values["business_outcome"], "Failed")
		self.assertEqual(log._values["technical_status"], "Failed")
		self.assertEqual(STORE.commits, 1)
		del original

	def test_retrieval_failure_does_not_invent_counts(self):
		from autods_principal.dealer_mgt.sync_log import persist_import_failure

		persist_import_failure(
			direction="Pull",
			dealer=DEALER,
			document_type="Dealer Connection",
			local_name="CONN-1",
			message="The AutoDS request exceeded the time limit.",
			execution_id="exec-timeout",
			trigger_type="Manual Pull",
		)
		log = [doc for (dt, _n), doc in STORE.docs.items() if dt == "Dealer Sync Log"][0]
		self.assertEqual(log._values.get("structured_result"), 1)
		self.assertNotEqual(log._values.get("stats_available"), 1)


if __name__ == "__main__":
	unittest.main()
