# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Mocked checks for the read-only Dealer Connection export preview."""

from __future__ import annotations

import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock

from autods_principal.autods_contract import map_claim, map_delivery
from autods_principal.autods_remote import EXPORT_METHOD
from autods_principal.dealer_mgt.export_preview import (
	ALREADY,
	BLOCKED,
	CANCEL,
	MAX_PREVIEW_ROWS,
	READY,
	READY_AFTER,
	UNKNOWN,
	analyze_export_preview,
	preview_remote_export,
)
from autods_principal.rules import PrincipalError, evaluate_claim, evaluate_delivery

ROOT = Path(__file__).resolve().parent
KEY = "preview-test-key"
SECRET = "preview-test-secret"
SITE = "dealer.example"
CODE = "D1"
URL = "https://dealer.example"
EXPORT_PATH = "/api/method/{0}".format(EXPORT_METHOD)
LOGIN_PATH = "/api/method/frappe.auth.get_logged_user"
MAKE = "EXM"
CHASSIS = "SYN-CHASSIS-1"
CHASSIS_B = "SYN-CHASSIS-2"


def connection(**overrides):
	payload = {
		"autods_url": URL,
		"api_key": KEY,
		"api_secret": SECRET,
		"credential_destination": URL,
	}
	payload.update(overrides)
	return payload


def delivery_row(**overrides):
	row = {
		"name": "VDN-TEST-0001",
		"docstatus": 1,
		"posting_date": "2026-12-20",
		"chassis_number": CHASSIS,
		"vehicle_unit": CHASSIS,
		"make": MAKE,
	}
	row.update(overrides)
	return row


def claim_row(**overrides):
	row = {
		"name": "WC-TEST-0001",
		"docstatus": 1,
		"repair_order": "RO-TEST-0001",
		"vehicle_unit": CHASSIS,
		"vehicle_chassis_number": CHASSIS,
		"failure_date": "2026-12-21",
		"odometer": "1200",
		"coverage": "Standard",
		"campaign": "",
		"failed_part_return": 0,
	}
	row.update(overrides)
	return row


def export_payload(deliveries=None, claims=None, site=SITE):
	return {
		"site_identifier": site,
		"dealer": CODE,
		"deliveries": deliveries if deliveries is not None else [delivery_row()],
		"claims": claims if claims is not None else [],
	}


def snapshot(**overrides):
	payload = {
		"dealer": CODE,
		"dealer_found": True,
		"dealer_status": "Active",
		"participation": "On AutoDS",
		"site_identifier": SITE,
		"dealer_code": CODE,
		"makes": [MAKE],
		"makes_readable": True,
		"appointments": [{"make": MAKE, "start_date": "2026-01-01", "end_date": "2026-12-31"}],
		"appointments_readable": True,
		"deliveries": [],
		"deliveries_readable": True,
		"claims": [],
		"claims_readable": True,
		"hidden_delivery_refs": [],
		"hidden_claim_refs": [],
	}
	payload.update(overrides)
	return payload


class ScriptedTransport:
	def __init__(self, routes):
		self.routes = routes
		self.calls = []

	def request(self, method, url, path, headers=None, body=None, deadline=None):
		self.calls.append({"method": method, "url": url, "path": path, "headers": dict(headers or {})})
		route = self.routes.get(path)
		if isinstance(route, Exception):
			raise route
		if callable(route):
			route = route(method, url, path, headers)
		if route is None:
			return 404, {}, b'{"exc_type":"DoesNotExistError"}'
		status, payload = route
		raw = payload if isinstance(payload, (bytes, bytearray)) else json.dumps(payload).encode("utf-8")
		return status, {"content-type": "application/json"}, raw


def login_ok():
	return 200, {"message": "dealer.api@example.com"}


def routes(export=None, **overrides):
	payload = {
		LOGIN_PATH: login_ok(),
		EXPORT_PATH: (200, {"message": export if export is not None else export_payload()}),
	}
	payload.update(overrides)
	return payload


def preview(export=None, local=None, conn=None, **kwargs):
	return preview_remote_export(
		conn or connection(),
		local or snapshot(),
		transport=ScriptedTransport(routes(export=export if export is not None else export_payload())),
		previewed_at="2026-12-29T01:00:00+00:00",
		**kwargs,
	)


def codes(row):
	return {item["code"] for item in row.get("findings") or []}


class TestPreviewRemoteExport(unittest.TestCase):
	def test_01_successful_remote_export_retrieval(self):
		result = preview()
		self.assertEqual(result["status"], "success")
		self.assertEqual(result["summary"]["delivery_count"], 1)
		self.assertEqual(result["deliveries"][0]["make"], MAKE)
		self.assertEqual(result["deliveries"][0]["chassis"], CHASSIS)
		self.assertNotIn("customer_name", json.dumps(result))

	def test_02_invalid_credentials(self):
		result = preview_remote_export(
			connection(),
			snapshot(),
			transport=ScriptedTransport(routes(**{LOGIN_PATH: (401, {"exc_type": "AuthenticationError"})})),
		)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "authentication_failure" for row in result["findings"]))
		self.assertNotIn(SECRET, json.dumps(result))

	def test_03_missing_credentials(self):
		transport = ScriptedTransport(routes())
		result = preview_remote_export(connection(api_secret=""), snapshot(), transport=transport)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "missing_credentials" for row in result["findings"]))
		self.assertEqual(transport.calls, [])

	def test_04_disabled_connection(self):
		transport = ScriptedTransport(routes())
		result = preview_remote_export(connection(), snapshot(), enabled=False, transport=transport)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "disabled_connection" for row in result["findings"]))
		self.assertEqual(transport.calls, [])

	def test_05_unbound_credentials(self):
		transport = ScriptedTransport(routes())
		result = preview_remote_export(
			connection(credential_destination="https://other.example"),
			snapshot(),
			transport=transport,
		)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "unbound_credentials" for row in result["findings"]))
		self.assertEqual(transport.calls, [])

	def test_06_unauthorized_local_user(self):
		frappe = _install_frappe_stub()
		from autods_principal.dealers.doctype.dealer_connection import dealer_connection

		doc = _connection_doc(dealer_connection)
		doc._allowed = {"read"}
		with self.assertRaises(PermissionError):
			doc.preview_remote_export()
		self.assertEqual(frappe.session.user, "Administrator")

	def test_07_local_user_permission_restrictions(self):
		local = snapshot(makes_readable=False, makes=[])
		result = analyze_export_preview(export_payload(), local)
		self.assertEqual(result["deliveries"][0]["import_status"], UNKNOWN)
		self.assertIn("local_record_hidden", codes(result["deliveries"][0]))

	def test_08_unsaved_dealer_connection(self):
		_install_frappe_stub()
		from autods_principal.dealers.doctype.dealer_connection import dealer_connection

		doc = _connection_doc(dealer_connection)
		doc._is_new = True
		with self.assertRaises(Exception):
			doc.preview_remote_export()

	def test_09_caller_supplied_destination_tampering(self):
		_install_frappe_stub()
		from autods_principal.dealers.doctype.dealer_connection import dealer_connection

		saved = _connection_doc(dealer_connection)
		tampered = _connection_doc(dealer_connection)
		tampered.autods_url = "https://evil.example"
		tampered.api_key = "caller-key"
		dealer_connection.frappe.get_doc = lambda *args, **kwargs: saved
		dealer_connection.preview_local_snapshot = lambda dealer: snapshot()
		called = {}

		def fake_preview(payload, snap, enabled=True):
			called["url"] = payload["autods_url"]
			called["key"] = payload["api_key"]
			return {"status": "success"}

		dealer_connection.build_preview_remote_export = fake_preview
		tampered.preview_remote_export()
		self.assertEqual(called["url"], URL)
		self.assertEqual(called["key"], KEY)

	def test_10_redirect_rejection(self):
		result = preview_remote_export(
			connection(),
			snapshot(),
			transport=ScriptedTransport(
				routes(**{LOGIN_PATH: PrincipalError("The dealer site redirected to another address.", "redirect")})
			),
		)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "network_failure" for row in result["findings"]))

	def test_11_network_timeout(self):
		result = preview_remote_export(
			connection(),
			snapshot(),
			transport=ScriptedTransport(
				routes(**{LOGIN_PATH: PrincipalError("The AutoDS request exceeded the time limit.", "timeout")})
			),
		)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "network_timeout" for row in result["findings"]))

	def test_12_invalid_remote_response(self):
		result = preview_remote_export(
			connection(),
			snapshot(),
			transport=ScriptedTransport(routes(**{EXPORT_PATH: (200, {"message": ["not-an-object"]})})),
		)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] in {"invalid_response", "invalid_export_contract"} for row in result["findings"]))

	def test_13_dealer_identity_mismatch(self):
		result = preview(export=export_payload(site="other.example"))
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "dealer_identity_mismatch" for row in result["findings"]))

	def test_14_oversized_remote_response(self):
		rows = [delivery_row(name="VDN-TEST-{0:04d}".format(index), chassis_number="SYN-{0}".format(index), vehicle_unit="SYN-{0}".format(index)) for index in range(MAX_PREVIEW_ROWS + 1)]
		result = preview(export=export_payload(deliveries=rows, claims=[]))
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "oversized_export" for row in result["findings"]))

	def test_15_empty_export(self):
		result = preview(export=export_payload(deliveries=[], claims=[]))
		self.assertEqual(result["status"], "success")
		self.assertEqual(result["import_readiness"], "empty")
		self.assertEqual(result["summary"]["total_rows"], 0)

	def test_16_existing_make(self):
		result = analyze_export_preview(export_payload(), snapshot())
		self.assertTrue(result["deliveries"][0]["checks"]["make_exists"])
		self.assertEqual(result["deliveries"][0]["import_status"], READY)

	def test_17_missing_make(self):
		result = analyze_export_preview(export_payload(), snapshot(makes=[], appointments=[]))
		self.assertEqual(result["deliveries"][0]["import_status"], BLOCKED)
		self.assertIn("missing_make", codes(result["deliveries"][0]))
		self.assertEqual(result["master_data_gaps"]["missing_makes"][0]["code"], MAKE)

	def test_18_missing_make_code(self):
		result = analyze_export_preview(export_payload(deliveries=[delivery_row(make="")]), snapshot())
		self.assertIn("missing_make_code", codes(result["deliveries"][0]))
		self.assertNotIn("missing_dealer_appointment", codes(result["deliveries"][0]))

	def test_19_existing_valid_dealer_appointment(self):
		result = analyze_export_preview(export_payload(), snapshot())
		self.assertTrue(result["deliveries"][0]["checks"]["appointment_covers_delivery_date"])

	def test_20_missing_dealer_appointment(self):
		result = analyze_export_preview(export_payload(), snapshot(appointments=[]))
		self.assertIn("missing_dealer_appointment", codes(result["deliveries"][0]))
		self.assertEqual(result["master_data_gaps"]["missing_appointments"][0]["make"], MAKE)

	def test_21_appointment_starts_after_delivery_date(self):
		local = snapshot(appointments=[{"make": MAKE, "start_date": "2026-12-21", "end_date": ""}])
		result = analyze_export_preview(export_payload(), local)
		self.assertIn("appointment_date_gap", codes(result["deliveries"][0]))
		self.assertTrue(result["master_data_gaps"]["appointment_date_gaps"])

	def test_22_appointment_ends_before_delivery_date(self):
		local = snapshot(appointments=[{"make": MAKE, "start_date": "2026-01-01", "end_date": "2026-12-19"}])
		result = analyze_export_preview(export_payload(), local)
		self.assertIn("appointment_date_gap", codes(result["deliveries"][0]))

	def test_23_multiple_independent_master_data_gaps(self):
		result = analyze_export_preview(export_payload(), snapshot(makes=[], appointments=[]))
		found = codes(result["deliveries"][0])
		self.assertIn("missing_make", found)
		self.assertIn("missing_dealer_appointment", found)

	def test_24_missing_delivery_date(self):
		result = analyze_export_preview(export_payload(deliveries=[delivery_row(posting_date="")]), snapshot())
		self.assertIn("missing_delivery_date", codes(result["deliveries"][0]))
		self.assertNotIn("appointment_date_gap", codes(result["deliveries"][0]))

	def test_25_invalid_delivery_date(self):
		result = analyze_export_preview(export_payload(deliveries=[delivery_row(posting_date="20-12-2026")]), snapshot())
		self.assertTrue({"invalid_delivery_date", "missing_delivery_date"} & codes(result["deliveries"][0]))

	def test_26_claim_with_existing_submitted_delivery(self):
		local = snapshot(
			deliveries=[
				{
					"name": "RDR-TEST-1",
					"dealer": CODE,
					"make": MAKE,
					"chassis": CHASSIS,
					"docstatus": 1,
					"dealer_document_reference": "VDN-OLD",
				}
			]
		)
		result = analyze_export_preview(export_payload(deliveries=[], claims=[claim_row()]), local)
		self.assertEqual(result["claims"][0]["import_status"], READY)
		self.assertEqual(result["claims"][0]["local_delivery_docstatus"], 1)

	def test_27_claim_with_existing_draft_delivery(self):
		local = snapshot(
			deliveries=[
				{
					"name": "RDR-TEST-1",
					"dealer": CODE,
					"make": MAKE,
					"chassis": CHASSIS,
					"docstatus": 0,
					"dealer_document_reference": "VDN-OLD",
				}
			]
		)
		result = analyze_export_preview(export_payload(deliveries=[], claims=[claim_row()]), local)
		self.assertEqual(result["claims"][0]["import_status"], READY)
		self.assertEqual(result["claims"][0]["local_delivery_docstatus"], 0)

	def test_28_claim_with_matching_ready_remote_delivery(self):
		result = analyze_export_preview(export_payload(claims=[claim_row()]), snapshot())
		self.assertEqual(result["deliveries"][0]["import_status"], READY)
		self.assertEqual(result["claims"][0]["import_status"], READY_AFTER)

	def test_29_claim_with_matching_blocked_remote_delivery(self):
		result = analyze_export_preview(export_payload(claims=[claim_row()]), snapshot(makes=[], appointments=[]))
		self.assertEqual(result["claims"][0]["import_status"], BLOCKED)
		self.assertIn("delivery_dependency_blocked", codes(result["claims"][0]))

	def test_30_claim_with_no_matching_delivery(self):
		result = analyze_export_preview(export_payload(deliveries=[], claims=[claim_row()]), snapshot())
		self.assertEqual(result["claims"][0]["import_status"], BLOCKED)
		self.assertIn("missing_delivery_dependency", codes(result["claims"][0]))

	def test_31_claim_matching_cancelled_delivery(self):
		result = analyze_export_preview(
			export_payload(deliveries=[delivery_row(docstatus=2)], claims=[claim_row()]),
			snapshot(),
		)
		self.assertTrue(result["deliveries"][0]["cancelled"])
		self.assertEqual(result["claims"][0]["import_status"], BLOCKED)
		self.assertIn("matching_delivery_cancelled", codes(result["claims"][0]))

	def test_32_claim_referencing_another_dealers_delivery(self):
		local = snapshot(
			deliveries=[
				{
					"name": "RDR-OTHER",
					"dealer": "OTHER",
					"make": MAKE,
					"chassis": CHASSIS,
					"docstatus": 1,
					"dealer_document_reference": "VDN-OTHER",
				}
			]
		)
		result = analyze_export_preview(export_payload(deliveries=[], claims=[claim_row()]), local)
		self.assertEqual(result["claims"][0]["import_status"], BLOCKED)
		self.assertEqual(result["claims"][0]["local_delivery_references"], [])

	def test_33_two_claims_referencing_the_same_delivery(self):
		result = analyze_export_preview(
			export_payload(claims=[claim_row(), claim_row(name="WC-TEST-0002")]),
			snapshot(),
		)
		self.assertEqual(result["claims"][0]["import_status"], READY_AFTER)
		self.assertEqual(result["claims"][1]["import_status"], READY_AFTER)

	def test_34_multiple_candidate_deliveries_for_the_same_chassis(self):
		result = analyze_export_preview(
			export_payload(
				deliveries=[
					delivery_row(),
					delivery_row(name="VDN-TEST-0002"),
				],
				claims=[claim_row()],
			),
			snapshot(),
		)
		self.assertIn("multiple_delivery_candidates", codes(result["claims"][0]))
		self.assertEqual(result["deliveries"][1]["import_status"], BLOCKED)
		self.assertIn("duplicate_chassis", codes(result["deliveries"][1]))

	def test_35_duplicate_rows_within_the_same_export(self):
		result = analyze_export_preview(
			export_payload(deliveries=[delivery_row(), delivery_row()]),
			snapshot(),
		)
		self.assertEqual(result["deliveries"][0]["import_status"], READY)
		self.assertEqual(result["deliveries"][1]["import_status"], ALREADY)

	def test_36_previously_imported_delivery(self):
		local = snapshot(
			deliveries=[
				{
					"name": "RDR-TEST-1",
					"dealer": CODE,
					"make": MAKE,
					"chassis": CHASSIS,
					"docstatus": 0,
					"dealer_document_reference": "VDN-TEST-0001",
				}
			]
		)
		result = analyze_export_preview(export_payload(), local)
		self.assertEqual(result["deliveries"][0]["import_status"], ALREADY)
		self.assertEqual(result["deliveries"][0]["existing_local_document"], "RDR-TEST-1")

	def test_37_previously_imported_claim(self):
		local = snapshot(
			deliveries=[
				{
					"name": "RDR-TEST-1",
					"dealer": CODE,
					"make": MAKE,
					"chassis": CHASSIS,
					"docstatus": 0,
					"dealer_document_reference": "VDN-OLD",
				}
			],
			claims=[
				{
					"name": "NWC-TEST-1",
					"dealer": CODE,
					"chassis": CHASSIS,
					"docstatus": 0,
					"dealer_document_reference": "WC-TEST-0001",
				}
			],
		)
		result = analyze_export_preview(export_payload(deliveries=[], claims=[claim_row()]), local)
		self.assertEqual(result["claims"][0]["import_status"], ALREADY)

	def test_38_cancellation_and_idempotency_behavior(self):
		local = snapshot(
			deliveries=[
				{
					"name": "RDR-TEST-1",
					"dealer": CODE,
					"make": MAKE,
					"chassis": CHASSIS,
					"docstatus": 1,
					"dealer_document_reference": "VDN-TEST-0001",
				}
			]
		)
		result = analyze_export_preview(export_payload(deliveries=[delivery_row(docstatus=2)]), local)
		self.assertEqual(result["deliveries"][0]["import_status"], CANCEL)

	def test_39_mixed_valid_and_invalid_rows(self):
		bad = delivery_row(name="VDN-TEST-BAD")
		bad["customer_name"] = "Hidden Person"
		result = analyze_export_preview(
			export_payload(deliveries=[delivery_row(), bad], claims=[claim_row()]),
			snapshot(),
		)
		self.assertEqual(result["deliveries"][0]["import_status"], READY)
		self.assertEqual(result["deliveries"][1]["import_status"], UNKNOWN)
		self.assertNotIn("Hidden Person", json.dumps(result))
		self.assertEqual(result["claims"][0]["import_status"], READY_AFTER)

	def test_40_secrets_never_appear_in_the_response(self):
		result = preview()
		dumped = json.dumps(result)
		self.assertNotIn(KEY, dumped)
		self.assertNotIn(SECRET, dumped)

	def test_41_unexpected_sensitive_fields_are_filtered(self):
		row = delivery_row()
		result = analyze_export_preview(export_payload(deliveries=[row]), snapshot())
		dumped = json.dumps(result)
		self.assertNotIn("repair_order", dumped)
		self.assertNotIn("grand_total", dumped)
		self.assertNotIn("failed_part_return", dumped)
		self.assertNotIn('"coverage"', dumped)

	def test_42_malicious_remote_html_is_safely_rendered(self):
		hostile = "<img src=x onerror=alert(1)>"
		result = analyze_export_preview(
			export_payload(deliveries=[delivery_row(make=hostile, chassis_number=hostile, vehicle_unit=hostile)]),
			snapshot(makes=[], appointments=[]),
		)
		self.assertEqual(result["deliveries"][0]["make"], hostile)
		js = (ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.js").read_text(encoding="utf-8")
		self.assertIn("frappe.utils.escape_html", js)
		self.assertIn("diagnostic_text(row.make)", js)
		self.assertIn("preview_gap_action(row)", js)
		self.assertNotIn("diagnostic_text(row.reason)", js)
		self.assertNotIn("innerHTML = row.make", js)

	def test_43_inaccessible_local_documents_are_not_disclosed(self):
		local = snapshot(hidden_delivery_refs=["VDN-TEST-0001"], deliveries=[])
		result = analyze_export_preview(export_payload(), local)
		self.assertEqual(result["deliveries"][0]["import_status"], UNKNOWN)
		self.assertIsNone(result["deliveries"][0]["existing_local_document"])
		self.assertNotIn("RDR-HIDDEN", json.dumps(result))

	def test_44_to_49_preview_is_read_only(self):
		_install_frappe_stub()
		from autods_principal.dealers.doctype.dealer_connection import dealer_connection

		doc = _connection_doc(dealer_connection)
		dealer_connection.frappe.get_doc = lambda *args, **kwargs: doc
		dealer_connection.preview_local_snapshot = lambda dealer: snapshot()
		dealer_connection.build_preview_remote_export = Mock(return_value={"status": "success"})
		dealer_connection.apply_rows = Mock()
		result = doc.preview_remote_export()
		self.assertEqual(result["status"], "success")
		self.assertFalse(doc._saved)
		self.assertEqual(doc.last_connect_ok, 0)
		self.assertEqual(SAVES, [])
		self.assertEqual(LOGS, [])
		dealer_connection.apply_rows.assert_not_called()
		source = (ROOT / "dealer_mgt" / "export_preview.py").read_text(encoding="utf-8")
		self.assertNotIn("apply_rows", source)
		self.assertNotIn("frappe.get_doc", source)
		self.assertNotIn("insert(", source)
		connection_source = (
			ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.py"
		).read_text(encoding="utf-8")
		preview_fn = connection_source.split("def preview_remote_export", 1)[1].split("def pull_export", 1)[0]
		self.assertNotIn("apply_rows", preview_fn)
		self.assertNotIn("write_sync_log", preview_fn)
		self.assertNotIn("mark_successful_sync", preview_fn)
		self.assertNotIn(".save(", preview_fn)
		js = (ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.js").read_text(encoding="utf-8")
		preview_js = js.split("function preview_remote_export", 1)[1]
		self.assertNotIn('frm.call("pull_export")', preview_js)
		self.assertNotIn("Pull Export", preview_js.split("function show_remote_export_preview", 1)[0])

	def test_50_summary_counts_reconcile_with_row_level_results(self):
		result = analyze_export_preview(
			export_payload(claims=[claim_row(), claim_row(name="WC-TEST-0002", vehicle_chassis_number=CHASSIS_B, vehicle_unit=CHASSIS_B)]),
			snapshot(makes=[], appointments=[]),
		)
		summary = result["summary"]
		rows = result["deliveries"] + result["claims"]
		self.assertEqual(summary["total_rows"], len(rows))
		self.assertEqual(summary["blocked_deliveries"], sum(1 for row in result["deliveries"] if row["import_status"] == BLOCKED))
		self.assertEqual(summary["blocked_claims"], sum(1 for row in result["claims"] if row["import_status"] == BLOCKED))
		self.assertEqual(
			summary["ready_for_import"]
			+ summary["ready_after_dependency"]
			+ summary["already_imported"]
			+ summary["ready_for_cancellation"]
			+ summary["blocked_deliveries"]
			+ summary["blocked_claims"]
			+ summary["invalid_rows"],
			summary["total_rows"],
		)

	def test_51_existing_connect_behavior_remains_unchanged(self):
		_install_frappe_stub()
		from autods_principal.dealers.doctype.dealer_connection import dealer_connection

		doc = _connection_doc(dealer_connection)
		dealer_connection.logged_user = Mock(return_value="dealer.api@example.com")
		dealer_connection.fetch_export = Mock(return_value={"site_identifier": SITE, "deliveries": [], "claims": []})
		dealer_connection.write_sync_log = lambda **kwargs: LOGS.append(kwargs)
		message = doc.connect()
		self.assertEqual(message, "Connected.")
		self.assertTrue(doc._saved)

	def test_52_diagnose_remote_settings_remains_unchanged(self):
		source = (
			ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.py"
		).read_text(encoding="utf-8")
		self.assertIn("def diagnose_remote_settings(", source)
		js = (ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.js").read_text(encoding="utf-8")
		self.assertIn('__("Diagnose Remote Settings")', js)
		self.assertIn('__("Preview Remote Export")', js)

	def test_53_pull_export_behavior_remains_unchanged(self):
		_install_frappe_stub()
		from autods_principal.dealers.doctype.dealer_connection import dealer_connection

		doc = _connection_doc(dealer_connection)
		dealer_connection.fetch_export = Mock(return_value={"site_identifier": SITE, "deliveries": [], "claims": []})
		dealer_connection.apply_rows = Mock(return_value={"accepted": 0, "rejected": 0, "row_count": 0})
		dealer_connection.mark_successful_sync = Mock()
		dealer_connection.write_sync_log = lambda **kwargs: LOGS.append(kwargs)
		result = doc.pull_export()
		self.assertEqual(result["accepted"], 0)
		dealer_connection.apply_rows.assert_called_once()

	def test_54_hourly_synchronization_behavior_remains_unchanged(self):
		source = (ROOT / "dealer_mgt" / "sync.py").read_text(encoding="utf-8")
		self.assertIn("doc.pull_export()", source)
		self.assertNotIn("preview_remote_export", source)
		hooks = (ROOT / "hooks.py").read_text(encoding="utf-8")
		self.assertIn("autods_principal.dealer_mgt.sync.pull_enabled_connections", hooks)

	def test_55_existing_import_validation_remains_unchanged(self):
		mapped = map_delivery(delivery_row())
		self.assertEqual(
			evaluate_delivery(
				dealer=CODE,
				dealer_found=True,
				dealer_status="Active",
				make=mapped["make"],
				make_found=True,
				appointed=True,
				chassis=mapped["chassis"],
				delivery_date=mapped["delivery_date"],
				source="AutoDS",
				duplicate=False,
				status="Draft",
				docstatus=0,
				submitting=False,
			),
			"Draft",
		)
		with self.assertRaises(PrincipalError):
			evaluate_delivery(
				dealer=CODE,
				dealer_found=True,
				dealer_status="Active",
				make=mapped["make"],
				make_found=False,
				appointed=False,
				chassis=mapped["chassis"],
				delivery_date=mapped["delivery_date"],
				source="AutoDS",
				duplicate=False,
				status="Draft",
				docstatus=0,
				submitting=False,
			)
		claim = map_claim(claim_row())
		with self.assertRaises(PrincipalError):
			evaluate_claim(
				dealer=CODE,
				dealer_found=True,
				dealer_status="Active",
				participation="On AutoDS",
				chassis=claim["chassis"],
				failure_date=claim["failure_date"],
				odometer=claim["odometer"],
				decision="",
				accepted_delivery=False,
				status="Draft",
				docstatus=0,
				submitting=False,
			)

	def test_56_preview_and_import_readiness_agree_on_representative_fixtures(self):
		ready = analyze_export_preview(export_payload(claims=[claim_row()]), snapshot())
		self.assertEqual(ready["deliveries"][0]["import_status"], READY)
		self.assertEqual(ready["claims"][0]["import_status"], READY_AFTER)
		blocked = analyze_export_preview(export_payload(), snapshot(makes=[]))
		self.assertEqual(blocked["deliveries"][0]["import_status"], BLOCKED)
		apply_source = (ROOT / "dealer_mgt" / "autods_apply.py").read_text(encoding="utf-8")
		self.assertIn("evaluate_delivery", apply_source)
		self.assertIn("captured_delivery", apply_source)
		preview_source = (ROOT / "dealer_mgt" / "export_preview.py").read_text(encoding="utf-8")
		self.assertIn("delivery_validation_findings", preview_source)
		self.assertIn("claim_validation_findings", preview_source)
		self.assertIn("map_delivery", preview_source)
		self.assertIn("map_claim", preview_source)

	def test_acceptance_scenario_a_then_master_data(self):
		export = export_payload(
			deliveries=[delivery_row()],
			claims=[claim_row(), claim_row(name="WC-TEST-0002")],
		)
		empty = snapshot(makes=[], appointments=[], deliveries=[], claims=[])
		first = analyze_export_preview(export, empty)
		self.assertEqual(len(first["master_data_gaps"]["missing_makes"]), 1)
		self.assertEqual(len(first["master_data_gaps"]["missing_appointments"]), 1)
		self.assertEqual(first["summary"]["blocked_deliveries"], 1)
		self.assertEqual(first["summary"]["blocked_claims"], 2)
		self.assertTrue(all("delivery_dependency_blocked" in codes(row) for row in first["claims"]))
		for gap in first["master_data_gaps"]["missing_delivery_dependencies"]:
			self.assertNotIn("_", gap["recommendation"])
			self.assertNotEqual(gap["recommendation"], gap["reason"])
			self.assertIn("delivery", gap["recommendation"].lower())
		self.assertTrue(any("unblock" in text.lower() or "blocked deliveries" in text.lower() for text in first["recommendations"]))
		ready = analyze_export_preview(export, snapshot())
		self.assertEqual(ready["deliveries"][0]["import_status"], READY)
		self.assertEqual(ready["claims"][0]["import_status"], READY_AFTER)
		self.assertEqual(ready["claims"][1]["import_status"], READY_AFTER)
		self.assertEqual(empty["makes"], [])
		self.assertEqual(empty["appointments"], [])

	def test_acceptance_scenario_b_then_master_data(self):
		export = export_payload(
			deliveries=[delivery_row()],
			claims=[
				claim_row(),
				claim_row(name="WC-TEST-0002", vehicle_chassis_number=CHASSIS_B, vehicle_unit=CHASSIS_B),
			],
		)
		empty = snapshot(makes=[], appointments=[], deliveries=[], claims=[])
		first = analyze_export_preview(export, empty)
		self.assertEqual(len(first["master_data_gaps"]["missing_makes"]), 1)
		self.assertEqual(len(first["master_data_gaps"]["missing_appointments"]), 1)
		self.assertEqual(first["summary"]["blocked_deliveries"], 1)
		self.assertIn("delivery_dependency_blocked", codes(first["claims"][0]))
		self.assertIn("missing_delivery_dependency", codes(first["claims"][1]))
		gap_actions = [
			row["recommendation"] for row in first["master_data_gaps"]["missing_delivery_dependencies"]
		]
		self.assertTrue(gap_actions)
		self.assertTrue(all("delivery_dependency_blocked" not in text for text in gap_actions))
		self.assertTrue(all("missing_delivery_dependency" not in text for text in gap_actions))
		ready = analyze_export_preview(export, snapshot())
		self.assertEqual(ready["deliveries"][0]["import_status"], READY)
		self.assertEqual(ready["claims"][0]["import_status"], READY_AFTER)
		self.assertEqual(ready["claims"][1]["import_status"], BLOCKED)
		self.assertIn("missing_delivery_dependency", codes(ready["claims"][1]))

	def test_preview_works_when_last_connect_failed_and_no_master_data(self):
		result = preview(local=snapshot(makes=[], appointments=[], deliveries=[]))
		self.assertEqual(result["status"], "success")
		self.assertEqual(result["import_readiness"], "blocked")

	def test_appointment_gap_does_not_treat_delivery_date_as_authorization_start(self):
		result = analyze_export_preview(export_payload(), snapshot(appointments=[]))
		joined = " ".join(result["recommendations"])
		self.assertIn("not proof of the authorized appointment start date", joined)


SAVES = []
LOGS = []


class _Doc:
	def __init__(self, **values):
		self.__dict__.update(values)

	def get(self, key, default=None):
		return getattr(self, key, default)

	def check_permission(self, permission):
		allowed = getattr(self, "_allowed", {"read", "write"})
		if permission not in allowed:
			raise PermissionError("Not permitted")

	def is_new(self):
		return bool(getattr(self, "_is_new", False))

	def get_password(self, field):
		return getattr(self, field, "")

	def save(self):
		self._saved = True
		SAVES.append(self.name)


def _install_frappe_stub():
	existing = sys.modules.get("frappe")
	if getattr(existing, "_autods_preview_stub", False) or getattr(existing, "_autods_diagnose_stub", False):
		if not hasattr(existing, "has_permission"):
			existing.has_permission = lambda *args, **kwargs: True
		return existing
	frappe = types.ModuleType("frappe")
	frappe._autods_preview_stub = True
	frappe.session = types.SimpleNamespace(user="Administrator")
	frappe.PermissionError = PermissionError
	frappe.AuthenticationError = PermissionError

	def whitelist(*args, **kwargs):
		def decorator(fn):
			return fn

		if args and callable(args[0]) and not kwargs:
			return args[0]
		return decorator

	def throw(message, exc=None):
		raise (exc or Exception)(message)

	frappe.whitelist = whitelist
	frappe.throw = throw
	frappe._ = lambda message: message
	frappe.db = types.SimpleNamespace(exists=lambda *args, **kwargs: True)
	frappe.has_permission = lambda *args, **kwargs: True
	frappe.get_doc = lambda *args, **kwargs: None
	frappe.get_list = lambda *args, **kwargs: []
	model = types.ModuleType("frappe.model")
	document = types.ModuleType("frappe.model.document")

	class Document:
		def is_new(self):
			return bool(getattr(self, "_is_new", False))

		def check_permission(self, permission):
			allowed = getattr(self, "_allowed", {"read", "write"})
			if permission not in allowed:
				raise PermissionError("Not permitted")

		def get_password(self, field):
			return getattr(self, field, "")

		def save(self):
			self._saved = True
			SAVES.append(getattr(self, "name", ""))

	document.Document = Document
	model.document = document
	frappe.model = model
	sys.modules["frappe"] = frappe
	sys.modules["frappe.model"] = model
	sys.modules["frappe.model.document"] = document
	return frappe


def _connection_doc(module):
	dealer = _Doc(
		name=CODE,
		dealer_code=CODE,
		site_identifier=SITE,
		participation="On AutoDS",
		status="Active",
		_allowed={"read", "write"},
	)
	module.dealer_row = lambda name: dealer
	doc = module.DealerConnection()
	doc.name = CODE
	doc.dealer = CODE
	doc.autods_url = URL
	doc.api_key = KEY
	doc.api_secret = SECRET
	doc.credential_destination = URL
	doc.enabled = 1
	doc.last_connect_ok = 0
	doc.last_connect_message = "failed"
	doc._allowed = {"read", "write"}
	doc._is_new = False
	doc._saved = False
	return doc


if __name__ == "__main__":
	unittest.main()
