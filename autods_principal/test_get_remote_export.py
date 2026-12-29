# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Mocked checks for read-only Dealer Connection export retrieval."""

from __future__ import annotations

import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock

from autods_principal.autods_remote import DIAGNOSTICS_METHOD, EXPORT_METHOD
from autods_principal.dealer_mgt.export_retrieve import (
	HASH_NOTE,
	payload_hash,
	retrieve_remote_export,
	retrieve_remote_export_diagnostics,
)
from autods_principal.rules import PrincipalError

ROOT = Path(__file__).resolve().parent
KEY = "retrieve-test-key"
SECRET = "retrieve-test-secret"
SITE = "dealer.example"
CODE = "D1"
URL = "https://dealer.example"
EXPORT_PATH = "/api/method/{0}".format(EXPORT_METHOD)
DIAGNOSTICS_PATH = "/api/method/{0}".format(DIAGNOSTICS_METHOD)
LOGIN_PATH = "/api/method/frappe.auth.get_logged_user"
MAKE = "EXM"
CHASSIS = "SYN-CHASSIS-1"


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
		"posting_date": "2026-12-20 08:15:00",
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


def export_payload(deliveries=None, claims=None, site=SITE, dealer=CODE):
	return {
		"site_identifier": site,
		"dealer": dealer,
		"deliveries": deliveries if deliveries is not None else [delivery_row()],
		"claims": claims if claims is not None else [claim_row()],
	}


def diagnostic_row(**overrides):
	row = {
		"document_type": "Vehicle Delivery Note",
		"name": "VDN-TEST-0001",
		"docstatus": 1,
		"eligible": 1,
		"company": "North Motors",
		"vehicle_make": MAKE,
		"category": "exported",
		"reason": "Exported.",
	}
	row.update(overrides)
	return row


def diagnostics_payload(**overrides):
	payload = {
		"site_identifier": SITE,
		"dealer": CODE,
		"exported_delivery_count": 1,
		"exported_claim_count": 1,
		"skipped_delivery_count": 0,
		"skipped_claim_count": 0,
		"exported_count": 2,
		"skipped_count": 0,
		"deliveries": [diagnostic_row()],
		"claims": [
			diagnostic_row(
				document_type="Warranty Claim",
				name="WC-TEST-0001",
			)
		],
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


def routes(export=None, diagnostics=None, **overrides):
	payload = {
		LOGIN_PATH: login_ok(),
		EXPORT_PATH: (200, {"message": export if export is not None else export_payload()}),
		DIAGNOSTICS_PATH: (200, {"message": diagnostics if diagnostics is not None else diagnostics_payload()}),
	}
	payload.update(overrides)
	return payload


def retrieve(export=None, conn=None, transport=None, **kwargs):
	client = transport or ScriptedTransport(routes(export=export if export is not None else export_payload()))
	return retrieve_remote_export(
		conn or connection(),
		dealer=CODE,
		site_identifier=SITE,
		dealer_code=CODE,
		transport=client,
		retrieved_at="2026-12-29T01:00:00+00:00",
		**kwargs,
	), client


def diagnose(diagnostics=None, conn=None, transport=None, **kwargs):
	client = transport or ScriptedTransport(
		routes(diagnostics=diagnostics if diagnostics is not None else diagnostics_payload())
	)
	return retrieve_remote_export_diagnostics(
		conn or connection(),
		dealer=CODE,
		site_identifier=SITE,
		dealer_code=CODE,
		transport=client,
		retrieved_at="2026-12-29T01:00:00+00:00",
		**kwargs,
	), client


class TestGetRemoteExport(unittest.TestCase):
	def test_t01_successful_retrieval_returns_source_payload(self):
		result, transport = retrieve()
		self.assertEqual(result["status"], "success")
		self.assertEqual(result["payload"]["deliveries"][0]["name"], "VDN-TEST-0001")
		self.assertEqual(result["payload"]["claims"][0]["name"], "WC-TEST-0001")
		self.assertEqual(result["summary"]["delivery_count"], 1)
		self.assertEqual(result["summary"]["claim_count"], 1)
		self.assertEqual(result["summary"]["total_rows"], 2)
		self.assertTrue(result["validation"]["site_matches"])
		self.assertTrue(result["validation"]["dealer_matches"])
		self.assertTrue(result["validation"]["contract_valid"])
		self.assertEqual(result["validation"]["duplicate_references"], 0)
		self.assertEqual(result["validation"]["draft_rows"], 0)
		self.assertIsInstance(result["validation"]["duplicate_references"], int)
		self.assertIsInstance(result["validation"]["draft_rows"], int)
		self.assertTrue(result["payload_hash"])
		self.assertEqual([call["path"] for call in transport.calls], [LOGIN_PATH, EXPORT_PATH])
		self.assertTrue(all(call["method"] == "GET" for call in transport.calls))

	def test_t02_invalid_credentials(self):
		result, _transport = retrieve(
			transport=ScriptedTransport(routes(**{LOGIN_PATH: (401, {"exc_type": "AuthenticationError"})}))
		)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "authentication_failure" for row in result["findings"]))
		self.assertIsNone(result["payload"])
		self.assertNotIn(SECRET, json.dumps(result))

	def test_t03_missing_credentials(self):
		transport = ScriptedTransport(routes())
		result, _client = retrieve(conn=connection(api_secret=""), transport=transport)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "missing_credentials" for row in result["findings"]))
		self.assertEqual(transport.calls, [])

	def test_t04_disabled_connection(self):
		transport = ScriptedTransport(routes())
		result, _client = retrieve(enabled=False, transport=transport)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "disabled_connection" for row in result["findings"]))
		self.assertEqual(transport.calls, [])

	def test_t05_unbound_credentials(self):
		transport = ScriptedTransport(routes())
		result, _client = retrieve(conn=connection(credential_destination="https://other.example"), transport=transport)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "unbound_credentials" for row in result["findings"]))
		self.assertEqual(transport.calls, [])

	def test_t06_unauthorized_local_user(self):
		_install_frappe_stub()
		from autods_principal.dealers.doctype.dealer_connection import dealer_connection

		doc = _connection_doc(dealer_connection)
		doc._allowed = {"read"}
		with self.assertRaises(PermissionError):
			doc.get_remote_export()

	def test_t07_guest_is_rejected(self):
		frappe = _install_frappe_stub()
		from autods_principal.dealers.doctype.dealer_connection import dealer_connection

		frappe.session.user = "Guest"
		doc = _connection_doc(dealer_connection)
		with self.assertRaises(Exception):
			doc.get_remote_export()
		frappe.session.user = "Administrator"

	def test_t08_unsaved_dealer_connection(self):
		_install_frappe_stub()
		from autods_principal.dealers.doctype.dealer_connection import dealer_connection

		doc = _connection_doc(dealer_connection)
		doc._is_new = True
		with self.assertRaises(Exception):
			doc.get_remote_export()

	def test_t09_caller_supplied_destination_tampering(self):
		_install_frappe_stub()
		from autods_principal.dealers.doctype.dealer_connection import dealer_connection

		saved = _connection_doc(dealer_connection)
		tampered = _connection_doc(dealer_connection)
		tampered.autods_url = "https://evil.example"
		tampered.api_key = "caller-key"
		dealer_connection.frappe.get_doc = lambda *args, **kwargs: saved
		called = {}

		def fake_retrieve(payload, **kwargs):
			called["url"] = payload["autods_url"]
			called["key"] = payload["api_key"]
			called["kwargs"] = kwargs
			return {"status": "success"}

		dealer_connection.build_retrieve_remote_export = fake_retrieve
		tampered.get_remote_export()
		self.assertEqual(called["url"], URL)
		self.assertEqual(called["key"], KEY)
		self.assertNotIn("autods_url", called["kwargs"])

	def test_t10_redirect_rejection(self):
		result, _client = retrieve(
			transport=ScriptedTransport(
				routes(**{LOGIN_PATH: PrincipalError("The dealer site redirected to another address.", "redirect")})
			)
		)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "network_failure" for row in result["findings"]))

	def test_t11_network_timeout(self):
		result, _client = retrieve(
			transport=ScriptedTransport(
				routes(**{LOGIN_PATH: PrincipalError("The AutoDS request exceeded the time limit.", "timeout")})
			)
		)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "network_timeout" for row in result["findings"]))

	def test_t12_invalid_json(self):
		result, _client = retrieve(
			transport=ScriptedTransport(routes(**{EXPORT_PATH: (200, b"not-json")}))
		)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "invalid_response" for row in result["findings"]))

	def test_t13_invalid_export_contract(self):
		result, _client = retrieve(export={"site_identifier": SITE, "deliveries": "nope", "claims": []})
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "invalid_export_contract" for row in result["findings"]))

	def test_t14_dealer_identity_mismatch(self):
		result, _client = retrieve(export=export_payload(site="other.example"))
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "dealer_identity_mismatch" for row in result["findings"]))

	def test_t15_empty_export_is_allowed(self):
		result, _client = retrieve(export=export_payload(deliveries=[], claims=[]))
		self.assertEqual(result["status"], "success")
		self.assertEqual(result["payload"]["deliveries"], [])
		self.assertEqual(result["payload"]["claims"], [])
		self.assertEqual(result["summary"]["delivery_count"], 0)
		self.assertEqual(result["summary"]["claim_count"], 0)
		self.assertEqual(result["summary"]["total_rows"], 0)

	def test_t16_returns_complete_source_payload_without_mapping(self):
		source = export_payload()
		result, _client = retrieve(export=source)
		self.assertEqual(result["payload"], source)
		self.assertEqual(result["payload"]["deliveries"][0]["posting_date"], source["deliveries"][0]["posting_date"])
		self.assertNotIn("summary", result["payload"])
		self.assertNotIn("validation", result["payload"])
		self.assertNotIn("dealer_document_reference", json.dumps(result["payload"]))
		duplicated, _client = retrieve(
			export=export_payload(
				deliveries=[delivery_row(), delivery_row()],
				claims=[claim_row(docstatus=0)],
			)
		)
		self.assertEqual(duplicated["status"], "success")
		self.assertEqual(duplicated["validation"]["duplicate_references"], 1)
		self.assertEqual(duplicated["validation"]["draft_rows"], 1)
		self.assertEqual(duplicated["payload"]["claims"][0]["docstatus"], 0)
		self.assertNotIn("kind", result["payload"]["deliveries"][0])
		retrieve_source = (ROOT / "dealer_mgt" / "export_retrieve.py").read_text(encoding="utf-8")
		self.assertNotIn("map_delivery", retrieve_source)
		self.assertNotIn("map_claim", retrieve_source)

	def test_t17_business_values_are_not_normalized(self):
		row = delivery_row(posting_date="2026-12-20 08:15:00")
		claim = claim_row(odometer="1200")
		result, _client = retrieve(export=export_payload(deliveries=[row], claims=[claim]))
		self.assertEqual(result["payload"]["deliveries"][0]["posting_date"], "2026-12-20 08:15:00")
		self.assertEqual(result["payload"]["claims"][0]["odometer"], "1200")

	def test_t18_prohibited_sensitive_fields_are_rejected(self):
		row = delivery_row()
		row["customer_name"] = "Hidden Person"
		result, _client = retrieve(export=export_payload(deliveries=[row], claims=[]))
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "prohibited_field" for row in result["findings"]))
		self.assertIsNone(result["payload"])
		self.assertNotIn("Hidden Person", json.dumps(result))

	def test_t19_secrets_never_appear_in_the_response(self):
		result, _client = retrieve()
		dumped = json.dumps(result)
		self.assertNotIn(KEY, dumped)
		self.assertNotIn(SECRET, dumped)

	def test_t20_hash_is_deterministic(self):
		first, _client = retrieve()
		second, _client = retrieve()
		self.assertEqual(first["payload_hash"], second["payload_hash"])
		self.assertEqual(first["payload_hash"], payload_hash(first["payload"]))
		self.assertEqual(first["hash_algorithm"], "SHA-256")

	def test_t21_hash_does_not_reorder_returned_payload(self):
		source = {
			"claims": [claim_row()],
			"deliveries": [delivery_row()],
			"dealer": CODE,
			"site_identifier": SITE,
		}
		result, _client = retrieve(export=source)
		self.assertEqual(list(result["payload"].keys()), ["claims", "deliveries", "dealer", "site_identifier"])
		reordered = {
			"site_identifier": SITE,
			"dealer": CODE,
			"deliveries": [delivery_row()],
			"claims": [claim_row()],
		}
		self.assertEqual(payload_hash(source), payload_hash(reordered))
		self.assertEqual(result["payload_hash"], payload_hash(reordered))

	def test_t22_matching_payloads_share_a_hash(self):
		first, _client = retrieve()
		second, _client = retrieve()
		self.assertEqual(first["payload"], second["payload"])
		self.assertEqual(first["payload_hash"], second["payload_hash"])

	def test_t23_different_payloads_have_different_hashes(self):
		first, _client = retrieve()
		changed, _client = retrieve(export=export_payload(deliveries=[delivery_row(make="OTH")]))
		self.assertNotEqual(first["payload_hash"], changed["payload_hash"])

	def test_t24_hash_note_is_stability_not_idempotency(self):
		result, _client = retrieve()
		self.assertEqual(result["hash_note"], HASH_NOTE)
		self.assertIn("stable", result["hash_note"].lower())
		self.assertIn("idempotency", result["hash_note"].lower())

	def test_t25_fresh_get_every_call(self):
		transport = ScriptedTransport(routes())
		retrieve(transport=transport)
		retrieve(transport=transport)
		export_calls = [call for call in transport.calls if call["path"] == EXPORT_PATH]
		self.assertEqual(len(export_calls), 2)
		self.assertTrue(all(call["method"] == "GET" for call in export_calls))

	def test_t26_does_not_map_or_normalize_rows(self):
		source = (ROOT / "dealer_mgt" / "export_retrieve.py").read_text(encoding="utf-8")
		self.assertNotIn("map_delivery", source)
		self.assertNotIn("map_claim", source)
		self.assertIn("inspect_export_payload", source)

	def test_t27_retrieval_is_read_only(self):
		SAVES.clear()
		LOGS.clear()
		_install_frappe_stub()
		from autods_principal.dealers.doctype.dealer_connection import dealer_connection

		doc = _connection_doc(dealer_connection)
		dealer_connection.frappe.get_doc = lambda *args, **kwargs: doc
		dealer_connection.build_retrieve_remote_export = Mock(return_value={"status": "success"})
		dealer_connection.apply_rows = Mock()
		result = doc.get_remote_export()
		self.assertEqual(result["status"], "success")
		self.assertFalse(doc._saved)
		self.assertEqual(doc.last_connect_ok, 0)
		self.assertEqual(SAVES, [])
		self.assertEqual(LOGS, [])
		dealer_connection.apply_rows.assert_not_called()
		source = (ROOT / "dealer_mgt" / "export_retrieve.py").read_text(encoding="utf-8")
		self.assertNotIn("apply_rows", source)
		self.assertNotIn("apply_export", source)
		self.assertNotIn("pull_export", source)
		self.assertNotIn("write_sync_log", source)
		self.assertNotIn("mark_successful_sync", source)
		self.assertNotIn("insert(", source)
		connection_source = (
			ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.py"
		).read_text(encoding="utf-8")
		retrieve_fn = connection_source.split("def get_remote_export", 1)[1].split("def pull_export", 1)[0]
		self.assertNotIn("apply_rows", retrieve_fn)
		self.assertNotIn("write_sync_log", retrieve_fn)
		self.assertNotIn("mark_successful_sync", retrieve_fn)
		self.assertNotIn(".save(", retrieve_fn)
		self.assertNotIn("connect(", retrieve_fn)
		self.assertNotIn("pull_export", retrieve_fn)

	def test_t28_does_not_call_connect_or_pull(self):
		js = (ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.js").read_text(encoding="utf-8")
		retrieve_js = js.split("function retrieve_remote_export", 1)[1]
		self.assertNotIn('frm.call("pull_export")', retrieve_js)
		self.assertNotIn('frm.call("connect")', retrieve_js)
		self.assertNotIn("frm.save", retrieve_js)
		self.assertIn('__("Retrieve Remote Export")', js)

	def test_t29_pull_export_behavior_remains_unchanged(self):
		SAVES.clear()
		LOGS.clear()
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

	def test_t30_preview_remote_export_remains_available(self):
		source = (
			ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.py"
		).read_text(encoding="utf-8")
		self.assertIn("def preview_remote_export(", source)
		js = (ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.js").read_text(encoding="utf-8")
		self.assertIn('__("Preview Remote Export")', js)
		self.assertIn('__("Retrieve Remote Export")', js)

	def test_t31_diagnose_remote_settings_remains_available(self):
		source = (
			ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.py"
		).read_text(encoding="utf-8")
		self.assertIn("def diagnose_remote_settings(", source)
		js = (ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.js").read_text(encoding="utf-8")
		self.assertIn('__("Diagnose Remote Settings")', js)

	def test_t32_connect_behavior_remains_unchanged(self):
		SAVES.clear()
		LOGS.clear()
		_install_frappe_stub()
		from autods_principal.dealers.doctype.dealer_connection import dealer_connection

		doc = _connection_doc(dealer_connection)
		dealer_connection.logged_user = Mock(return_value="dealer.api@example.com")
		dealer_connection.fetch_export = Mock(return_value={"site_identifier": SITE, "deliveries": [], "claims": []})
		dealer_connection.write_sync_log = lambda **kwargs: LOGS.append(kwargs)
		message = doc.connect()
		self.assertEqual(message, "Connected.")
		self.assertTrue(doc._saved)

	def test_t33_hourly_synchronization_remains_unchanged(self):
		source = (ROOT / "dealer_mgt" / "sync.py").read_text(encoding="utf-8")
		self.assertIn("doc.pull_export()", source)
		self.assertNotIn("get_remote_export", source)
		hooks = (ROOT / "hooks.py").read_text(encoding="utf-8")
		self.assertIn("autods_principal.dealer_mgt.sync.pull_enabled_connections", hooks)

	def test_t34_https_is_required(self):
		transport = ScriptedTransport(routes())
		result, _client = retrieve(conn=connection(autods_url="http://dealer.example"), transport=transport)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "invalid_url" for row in result["findings"]))
		self.assertEqual(transport.calls, [])

	def test_t35_oversized_response_fails_safely(self):
		result, _client = retrieve(
			transport=ScriptedTransport(
				routes(**{EXPORT_PATH: PrincipalError("The dealer response exceeded the size limit.", "oversized")})
			)
		)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "oversized_export" for row in result["findings"]))
		self.assertIsNone(result["payload"])

	def test_t36_malicious_remote_html_is_safely_rendered(self):
		hostile = "<img src=x onerror=alert(1)>"
		result, _client = retrieve(export=export_payload(deliveries=[delivery_row(make=hostile)], claims=[]))
		self.assertEqual(result["status"], "success")
		self.assertEqual(result["payload"]["deliveries"][0]["make"], hostile)
		js = (ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.js").read_text(encoding="utf-8")
		self.assertIn("frappe.utils.escape_html", js)
		self.assertIn("diagnostic_text(source)", js)
		self.assertNotIn("innerHTML = source", js)

	def test_t37_fixtures_do_not_hardcode_live_sites_or_names(self):
		blobs = [
			(ROOT / "dealer_mgt" / "export_retrieve.py").read_text(encoding="utf-8"),
			(ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.py").read_text(
				encoding="utf-8"
			),
			(ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.js").read_text(
				encoding="utf-8"
			),
			SITE,
			CODE,
			URL,
			"VDN-TEST-0001",
			"WC-TEST-0001",
		]
		for blob in blobs:
			self.assertNotIn("principal.s.frappe.cloud", blob)
			self.assertNotIn("autods.s.frappe.cloud", blob)
			self.assertNotIn("AutoDS Motors", blob)
		self.assertEqual(SITE, "dealer.example")
		self.assertEqual(CODE, "D1")

	def test_t38_diagnostics_returns_remote_counts(self):
		result, transport = diagnose()
		self.assertEqual(result["status"], "success")
		self.assertEqual(result["payload"]["exported_delivery_count"], 1)
		self.assertEqual(result["payload"]["exported_claim_count"], 1)
		self.assertEqual(result["payload"]["skipped_count"], 0)
		self.assertEqual([call["path"] for call in transport.calls], [LOGIN_PATH, DIAGNOSTICS_PATH])

	def test_t39_diagnostics_failure_does_not_block_retrieval(self):
		failed, _client = diagnose(
			transport=ScriptedTransport(routes(**{DIAGNOSTICS_PATH: (403, {"exc_type": "PermissionError"})}))
		)
		self.assertEqual(failed["status"], "failed")
		retrieved, _client = retrieve()
		self.assertEqual(retrieved["status"], "success")
		source = (
			ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.py"
		).read_text(encoding="utf-8")
		retrieve_fn = source.split("def get_remote_export(", 1)[1].split("def get_remote_export_diagnostics", 1)[0]
		self.assertNotIn("get_remote_export_diagnostics", retrieve_fn)
		self.assertNotIn("fetch_export_diagnostics", retrieve_fn)

	def test_t40_diagnostics_are_read_only(self):
		SAVES.clear()
		LOGS.clear()
		_install_frappe_stub()
		from autods_principal.dealers.doctype.dealer_connection import dealer_connection

		doc = _connection_doc(dealer_connection)
		dealer_connection.frappe.get_doc = lambda *args, **kwargs: doc
		dealer_connection.build_retrieve_remote_export_diagnostics = Mock(return_value={"status": "success"})
		result = doc.get_remote_export_diagnostics()
		self.assertEqual(result["status"], "success")
		self.assertFalse(doc._saved)
		self.assertEqual(SAVES, [])
		self.assertEqual(LOGS, [])
		source = (
			ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.py"
		).read_text(encoding="utf-8")
		diag_fn = source.split("def get_remote_export_diagnostics", 1)[1].split("def pull_export", 1)[0]
		self.assertNotIn("apply_rows", diag_fn)
		self.assertNotIn("write_sync_log", diag_fn)
		self.assertNotIn(".save(", diag_fn)

	def test_t41_diagnostics_do_not_invent_counts(self):
		missing = diagnostics_payload()
		del missing["exported_count"]
		result, _client = diagnose(diagnostics=missing)
		self.assertEqual(result["status"], "failed")
		self.assertIsNone(result["payload"])
		source = (ROOT / "dealer_mgt" / "export_retrieve.py").read_text(encoding="utf-8")
		self.assertNotIn("exported_count =", source)
		self.assertIn("Counts are taken from the remote payload.", source)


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
	if getattr(existing, "_autods_retrieve_stub", False) or getattr(existing, "_autods_preview_stub", False) or getattr(
		existing, "_autods_diagnose_stub", False
	):
		if not hasattr(existing, "has_permission"):
			existing.has_permission = lambda *args, **kwargs: True
		existing.session.user = "Administrator"
		return existing
	frappe = types.ModuleType("frappe")
	frappe._autods_retrieve_stub = True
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
