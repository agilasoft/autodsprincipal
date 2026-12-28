# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Mocked checks for the read-only Dealer Connection remote settings diagnostic."""

from __future__ import annotations

import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock

from autods_principal.autods_remote import (
	PRINCIPAL_SETTINGS_PATH,
	diagnose_remote_identity,
	fetch_principal_settings,
)
from autods_principal.rules import PrincipalError

ROOT = Path(__file__).resolve().parent
KEY = "diag-test-key"
SECRET = "diag-test-secret"
SITE = "dealer.example"
CODE = "D1"
URL = "https://dealer.example"


def connection(**overrides):
	payload = {
		"autods_url": URL,
		"api_key": KEY,
		"api_secret": SECRET,
		"credential_destination": URL,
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


def settings_ok(site=SITE, code=CODE, **extra):
	data = {
		"name": "Principal Settings",
		"doctype": "Principal Settings",
		"site_identifier": site,
		"dealer_code": code,
		"api_key": "remote-should-not-leak",
		"api_secret": "remote-secret-should-not-leak",
		"connections": [{"api_secret": "child-secret"}],
	}
	data.update(extra)
	return 200, {"data": data}


def routes(**overrides):
	payload = {
		"/api/method/frappe.auth.get_logged_user": login_ok(),
		PRINCIPAL_SETTINGS_PATH: settings_ok(),
		"/api/method/autods.principal_management.principal_export.get_export": (
			200,
			{"message": {"site_identifier": SITE, "dealer": CODE, "deliveries": [], "claims": []}},
		),
	}
	payload.update(overrides)
	return payload


class TestDiagnoseRemoteSettings(unittest.TestCase):
	def test_principal_settings_path_is_the_encoded_single_resource(self):
		self.assertEqual(
			PRINCIPAL_SETTINGS_PATH,
			"/api/resource/Principal%20Settings/Principal%20Settings",
		)

	def test_successful_remote_settings_retrieval(self):
		transport = ScriptedTransport(routes())
		result = fetch_principal_settings(connection(), transport=transport)
		self.assertEqual(result, {"site_identifier": SITE, "dealer_code": CODE})
		self.assertEqual(transport.calls[0]["path"], PRINCIPAL_SETTINGS_PATH)
		self.assertEqual(transport.calls[0]["method"], "GET")
		self.assertNotIn("api_secret", result)
		self.assertNotIn("connections", result)

	def test_matching_site_identifier_and_dealer_code(self):
		result = diagnose_remote_identity(
			connection(),
			expected_site=SITE,
			expected_dealer_code=CODE,
			transport=ScriptedTransport(routes()),
		)
		self.assertEqual(result["status"], "success")
		self.assertTrue(result["checks"]["site_identifier"]["match"])
		self.assertTrue(result["checks"]["dealer_code"]["match"])
		self.assertEqual(result["findings"], [])

	def test_site_identifier_mismatch(self):
		result = diagnose_remote_identity(
			connection(),
			expected_site=SITE,
			expected_dealer_code=CODE,
			transport=ScriptedTransport(routes(**{PRINCIPAL_SETTINGS_PATH: settings_ok(site="other.example")})),
		)
		self.assertEqual(result["status"], "mismatch")
		self.assertFalse(result["checks"]["site_identifier"]["match"])
		self.assertEqual(result["checks"]["site_identifier"]["actual"], "other.example")
		self.assertTrue(any(row["code"] == "site_identifier_mismatch" for row in result["findings"]))

	def test_dealer_code_mismatch(self):
		result = diagnose_remote_identity(
			connection(),
			expected_site=SITE,
			expected_dealer_code=CODE,
			transport=ScriptedTransport(routes(**{PRINCIPAL_SETTINGS_PATH: settings_ok(code="ZZ")})),
		)
		self.assertEqual(result["status"], "mismatch")
		self.assertFalse(result["checks"]["dealer_code"]["match"])
		self.assertTrue(any(row["code"] == "dealer_code_mismatch" for row in result["findings"]))

	def test_missing_site_identifier(self):
		result = diagnose_remote_identity(
			connection(),
			expected_site=SITE,
			expected_dealer_code=CODE,
			transport=ScriptedTransport(routes(**{PRINCIPAL_SETTINGS_PATH: settings_ok(site="")})),
		)
		self.assertEqual(result["status"], "mismatch")
		self.assertTrue(any(row["code"] == "missing_site_identifier" for row in result["findings"]))

	def test_missing_dealer_code(self):
		result = diagnose_remote_identity(
			connection(),
			expected_site=SITE,
			expected_dealer_code=CODE,
			transport=ScriptedTransport(routes(**{PRINCIPAL_SETTINGS_PATH: settings_ok(code="")})),
		)
		self.assertEqual(result["status"], "mismatch")
		self.assertTrue(any(row["code"] == "missing_dealer_code" for row in result["findings"]))

	def test_remote_authentication_failure(self):
		result = diagnose_remote_identity(
			connection(),
			expected_site=SITE,
			expected_dealer_code=CODE,
			transport=ScriptedTransport(
				routes(**{"/api/method/frappe.auth.get_logged_user": (401, {"exc_type": "AuthenticationError"})})
			),
		)
		self.assertEqual(result["status"], "failed")
		self.assertEqual(result["checks"]["authentication"]["status"], "failed")
		self.assertTrue(any(row["code"] == "authentication_failure" for row in result["findings"]))
		self.assertNotIn(SECRET, json.dumps(result))

	def test_remote_permission_denied(self):
		result = diagnose_remote_identity(
			connection(),
			expected_site=SITE,
			expected_dealer_code=CODE,
			transport=ScriptedTransport(routes(**{PRINCIPAL_SETTINGS_PATH: (403, {"exc_type": "PermissionError"})})),
		)
		self.assertEqual(result["status"], "failed")
		self.assertEqual(result["checks"]["authentication"]["status"], "passed")
		self.assertTrue(any(row["code"] == "permission_denied" for row in result["findings"]))

	def test_missing_remote_principal_settings_doctype(self):
		result = diagnose_remote_identity(
			connection(),
			expected_site=SITE,
			expected_dealer_code=CODE,
			transport=ScriptedTransport(routes(**{PRINCIPAL_SETTINGS_PATH: (404, {"exc_type": "DoesNotExistError"})})),
		)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "doctype_not_found" for row in result["findings"]))

	def test_malformed_remote_response(self):
		result = diagnose_remote_identity(
			connection(),
			expected_site=SITE,
			expected_dealer_code=CODE,
			transport=ScriptedTransport(routes(**{PRINCIPAL_SETTINGS_PATH: (200, {"data": ["not-a-document"]})})),
		)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "invalid_response" for row in result["findings"]))

	def test_network_timeout(self):
		result = diagnose_remote_identity(
			connection(),
			expected_site=SITE,
			expected_dealer_code=CODE,
			transport=ScriptedTransport(
				routes(
					**{
						"/api/method/frappe.auth.get_logged_user": PrincipalError(
							"The AutoDS request exceeded the time limit.", "timeout"
						)
					}
				)
			),
		)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "network_timeout" for row in result["findings"]))

	def test_disabled_dealer_connection(self):
		transport = ScriptedTransport(routes())
		result = diagnose_remote_identity(
			connection(),
			expected_site=SITE,
			expected_dealer_code=CODE,
			enabled=False,
			transport=transport,
		)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "disabled_connection" for row in result["findings"]))
		self.assertEqual(transport.calls, [])

	def test_missing_api_credentials(self):
		transport = ScriptedTransport(routes())
		result = diagnose_remote_identity(
			connection(api_secret=""),
			expected_site=SITE,
			expected_dealer_code=CODE,
			transport=transport,
		)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "missing_credentials" for row in result["findings"]))
		self.assertEqual(transport.calls, [])

	def test_credential_destination_mismatch(self):
		transport = ScriptedTransport(routes())
		result = diagnose_remote_identity(
			connection(credential_destination="https://other.example"),
			expected_site=SITE,
			expected_dealer_code=CODE,
			transport=transport,
		)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "unbound_credentials" for row in result["findings"]))
		self.assertEqual(transport.calls, [])

	def test_redirect_rejection(self):
		result = diagnose_remote_identity(
			connection(),
			expected_site=SITE,
			expected_dealer_code=CODE,
			transport=ScriptedTransport(
				routes(
					**{
						"/api/method/frappe.auth.get_logged_user": PrincipalError(
							"The dealer site redirected to another address.", "redirect"
						)
					}
				)
			),
		)
		self.assertEqual(result["status"], "failed")
		self.assertTrue(any(row["code"] == "https_failure" for row in result["findings"]))

	def test_secret_redaction(self):
		result = diagnose_remote_identity(
			connection(),
			expected_site=SITE,
			expected_dealer_code=CODE,
			transport=ScriptedTransport(
				routes(
					**{
						"/api/method/frappe.auth.get_logged_user": PrincipalError(
							"token {0}:{1} failed".format(KEY, SECRET),
							"auth",
						)
					}
				)
			),
		)
		dumped = json.dumps(result)
		self.assertNotIn(KEY, dumped)
		self.assertNotIn(SECRET, dumped)
		self.assertIn("[redacted]", dumped)

	def test_filtering_sensitive_remote_response_fields(self):
		transport = ScriptedTransport(routes())
		result = fetch_principal_settings(connection(), transport=transport)
		self.assertEqual(set(result), {"site_identifier", "dealer_code"})
		diagnostic = diagnose_remote_identity(
			connection(),
			expected_site=SITE,
			expected_dealer_code=CODE,
			transport=ScriptedTransport(routes()),
		)
		dumped = json.dumps(diagnostic)
		self.assertNotIn("remote-secret-should-not-leak", dumped)
		self.assertNotIn("child-secret", dumped)
		self.assertNotIn("remote-should-not-leak", dumped)

	def test_malicious_html_in_remote_values_is_returned_as_text(self):
		hostile = '<img src=x onerror=alert(1)>'
		result = diagnose_remote_identity(
			connection(),
			expected_site=SITE,
			expected_dealer_code=CODE,
			transport=ScriptedTransport(routes(**{PRINCIPAL_SETTINGS_PATH: settings_ok(site=hostile)})),
		)
		self.assertEqual(result["checks"]["site_identifier"]["actual"], hostile)
		js = (ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.js").read_text(
			encoding="utf-8"
		)
		self.assertIn("frappe.utils.escape_html", js)
		self.assertIn("diagnostic_text(site.actual)", js)
		self.assertNotIn("innerHTML = site.actual", js)

	def test_arbitrary_remote_path_is_rejected(self):
		from autods_principal.autods_remote import remote_request

		with self.assertRaises(PrincipalError) as caught:
			remote_request(
				connection(),
				"GET",
				"/api/resource/User/Administrator",
				transport=ScriptedTransport(routes()),
			)
		self.assertEqual(caught.exception.category, "configuration")

	def test_diagnostic_works_after_failed_connect_state(self):
		result = diagnose_remote_identity(
			connection(),
			expected_site="Dealer.Example",
			expected_dealer_code=CODE,
			transport=ScriptedTransport(routes()),
		)
		self.assertEqual(result["status"], "success")
		self.assertTrue(result["checks"]["site_identifier"]["match"])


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


SAVES = []
LOGS = []
EXPORTS = []


def _install_frappe_stub():
	if getattr(sys.modules.get("frappe"), "_autods_diagnose_stub", False):
		return sys.modules["frappe"]
	frappe = types.ModuleType("frappe")
	frappe._autods_diagnose_stub = True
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

	def _(message):
		return message

	db = types.SimpleNamespace(exists=lambda *args, **kwargs: True)
	frappe.whitelist = whitelist
	frappe.throw = throw
	frappe._ = _
	frappe.db = db
	frappe.get_doc = lambda *args, **kwargs: None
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
			SAVES.append(self.name)

	document.Document = Document
	model.document = document
	frappe.model = model
	sys.modules["frappe"] = frappe
	sys.modules["frappe.model"] = model
	sys.modules["frappe.model.document"] = document
	translate = types.ModuleType("frappe")
	return frappe


class TestDealerConnectionDiagnosticMethod(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.frappe = _install_frappe_stub()
		from autods_principal.dealer_mgt import lookup, sync_log
		from autods_principal.dealers.doctype.dealer_connection import dealer_connection

		cls.module = dealer_connection
		cls.lookup = lookup
		cls.sync_log = sync_log

	def setUp(self):
		SAVES.clear()
		LOGS.clear()
		EXPORTS.clear()
		self.frappe.session.user = "Administrator"
		self.dealer = _Doc(
			name="D1",
			dealer_code=CODE,
			site_identifier=SITE,
			participation="On AutoDS",
			_allowed={"read", "write"},
		)
		self.doc = self.module.DealerConnection()
		self.doc.name = "D1"
		self.doc.dealer = "D1"
		self.doc.autods_url = URL
		self.doc.api_key = KEY
		self.doc.api_secret = SECRET
		self.doc.credential_destination = URL
		self.doc.enabled = 1
		self.doc.last_connect_ok = 0
		self.doc.last_connect_message = "The export site identifier does not match this dealer."
		self.doc._allowed = {"read", "write"}
		self.doc._is_new = False
		self.doc._saved = False
		self.module.dealer_row = lambda name: self.dealer
		self.module.write_sync_log = lambda **kwargs: LOGS.append(kwargs)
		self.original_fetch = self.module.fetch_export
		self.original_logged = self.module.logged_user
		self.original_diagnose = self.module.diagnose_remote_identity

	def tearDown(self):
		self.module.fetch_export = self.original_fetch
		self.module.logged_user = self.original_logged
		self.module.diagnose_remote_identity = self.original_diagnose

	def test_unauthorized_local_user(self):
		self.doc._allowed = {"read"}
		with self.assertRaises(PermissionError):
			self.doc.diagnose_remote_settings()
		self.assertEqual(SAVES, [])
		self.assertEqual(LOGS, [])

	def test_no_local_or_remote_document_mutations(self):
		self.module.frappe.get_doc = lambda *args, **kwargs: self.doc
		self.module.diagnose_remote_identity = Mock(
			return_value={"status": "success", "findings": [], "recommendations": []}
		)
		result = self.doc.diagnose_remote_settings()
		self.assertEqual(result["status"], "success")
		self.assertFalse(self.doc._saved)
		self.assertEqual(self.doc.last_connect_ok, 0)
		self.assertEqual(self.doc.last_connect_message, "The export site identifier does not match this dealer.")
		self.assertEqual(SAVES, [])
		self.assertEqual(LOGS, [])
		self.module.diagnose_remote_identity.assert_called_once()
		kwargs = self.module.diagnose_remote_identity.call_args.kwargs
		self.assertEqual(kwargs["expected_site"], SITE)
		self.assertEqual(kwargs["expected_dealer_code"], CODE)

	def test_existing_connect_behavior_remains_unchanged(self):
		self.module.logged_user = Mock(return_value="dealer.api@example.com")
		self.module.fetch_export = Mock(return_value={"site_identifier": SITE, "deliveries": [], "claims": []})
		message = self.doc.connect()
		self.assertEqual(message, "Connected.")
		self.assertTrue(self.doc._saved)
		self.assertEqual(self.doc.last_connect_ok, 1)
		self.assertEqual(LOGS[0]["direction"], "Connect")
		self.module.fetch_export.assert_called_once()

	def test_existing_pull_export_behavior_remains_unchanged(self):
		self.module.fetch_export = Mock(return_value={"site_identifier": SITE, "deliveries": [], "claims": []})
		self.module.apply_rows = Mock(return_value={"accepted": 0, "rejected": 0, "row_count": 0})
		self.module.mark_successful_sync = Mock()
		result = self.doc.pull_export()
		self.assertEqual(result["accepted"], 0)
		self.assertEqual(LOGS[0]["direction"], "Pull")
		self.module.fetch_export.assert_called_once()
		self.module.mark_successful_sync.assert_called_once_with("D1")
		self.assertFalse(self.doc._saved)

	def test_js_does_not_auto_run_connect_or_pull_after_diagnostic(self):
		js = (ROOT / "dealers" / "doctype" / "dealer_connection" / "dealer_connection.js").read_text(
			encoding="utf-8"
		)
		self.assertIn('__("Diagnose Remote Settings")', js)
		self.assertIn('__("Connection")', js)
		diagnose_fn = js.split("function diagnose_remote_settings", 1)[1]
		self.assertNotIn('frm.call("connect")', diagnose_fn)
		self.assertNotIn('frm.call("pull_export")', diagnose_fn)
		self.assertIn("freeze: true", js)


if __name__ == "__main__":
	unittest.main()
