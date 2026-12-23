# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Two-site HTTPS checks that use the real Principal remote client.

These tests start a local dealer HTTPS stub. They do not start a Frappe site.
When the AutoDS app is available, the reverse client is exercised too.
"""

import json
import os
import ssl
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from autods_principal.autods_contract import inspect_export_payload
from autods_principal.autods_remote import fetch_export, logged_user, post_inbound
from autods_principal.rules import PrincipalError

DEALER_KEY = "deal-key"
DEALER_SECRET = "deal-secret"
PRINCIPAL_KEY = "prin-key"
PRINCIPAL_SECRET = "prin-secret"


def _auth_ok(header, key, secret):
	return header == "token {0}:{1}".format(key, secret)


class _JsonHandler(BaseHTTPRequestHandler):
	def log_message(self, format, *args):
		return

	def _send(self, status, payload):
		body = json.dumps(payload).encode("utf-8")
		self.send_response(status)
		self.send_header("Content-Type", "application/json")
		self.send_header("Content-Length", str(len(body)))
		self.end_headers()
		self.wfile.write(body)

	def _read_json(self):
		length = int(self.headers.get("Content-Length") or 0)
		raw = self.rfile.read(length) if length else b"{}"
		return json.loads(raw.decode("utf-8") or "{}")


class DealerState:
	def __init__(self):
		self.deliveries = [
			{
				"name": "VDN-1",
				"docstatus": 1,
				"posting_date": "2026-02-01",
				"chassis_number": "CHS1",
				"vehicle_unit": "CHS1",
				"make": "TOY",
			}
		]
		self.claims = [
			{
				"name": "WC-1",
				"docstatus": 1,
				"repair_order": "RO-1",
				"vehicle_unit": "CHS1",
				"vehicle_chassis_number": "CHS1",
				"failure_date": "2026-03-01",
				"odometer": "1200",
				"coverage": "Standard",
				"campaign": "",
				"failed_part_return": 0,
			}
		]
		self.decisions = {}
		self.targets = {}
		self.fail_next = 0


STATE = DealerState()


class DealerHandler(_JsonHandler):
	def do_GET(self):
		parsed = urlparse(self.path)
		if parsed.path == "/api/method/frappe.auth.get_logged_user":
			if STATE.fail_next:
				STATE.fail_next -= 1
				return self._send(503, {"exc": "busy"})
			if not _auth_ok(self.headers.get("Authorization"), DEALER_KEY, DEALER_SECRET):
				return self._send(401, {"exc": "auth"})
			return self._send(200, {"message": "dealer.api@example.com"})
		if parsed.path == "/api/method/autods.principal_management.principal_export.get_export":
			if not _auth_ok(self.headers.get("Authorization"), DEALER_KEY, DEALER_SECRET):
				return self._send(401, {"exc": "auth"})
			return self._send(
				200,
				{
					"message": {
						"site_identifier": "dealer.test",
						"dealer": "AM",
						"deliveries": STATE.deliveries,
						"claims": STATE.claims,
					}
				},
			)
		return self._send(404, {"exc": "missing"})

	def do_POST(self):
		parsed = urlparse(self.path)
		if parsed.path != "/api/method/autods.principal_management.principal_inbound.receive":
			return self._send(404, {"exc": "missing"})
		if not _auth_ok(self.headers.get("Authorization"), DEALER_KEY, DEALER_SECRET):
			return self._send(401, {"exc": "auth"})
		payload = self._read_json()
		if payload.get("kind") == "decision":
			STATE.decisions[payload["dealer_document_reference"]] = payload["decision"]
			return self._send(200, {"message": payload["decision"]})
		if payload.get("kind") == "target":
			STATE.targets[payload["vehicle_make"]] = payload["quantity"]
			return self._send(200, {"message": "PT-1"})
		return self._send(417, {"exc": "bad kind"})


class PrincipalState:
	def __init__(self):
		self.deliveries = {}
		self.claims = {}


PRINCIPAL = PrincipalState()


class PrincipalHandler(_JsonHandler):
	def do_GET(self):
		parsed = urlparse(self.path)
		if parsed.path == "/api/method/frappe.auth.get_logged_user":
			if not _auth_ok(self.headers.get("Authorization"), PRINCIPAL_KEY, PRINCIPAL_SECRET):
				return self._send(401, {"exc": "auth"})
			return self._send(200, {"message": "principal.api@example.com"})
		if parsed.path == "/api/method/autods_principal.principal.integration.ping":
			if not _auth_ok(self.headers.get("Authorization"), PRINCIPAL_KEY, PRINCIPAL_SECRET):
				return self._send(401, {"exc": "auth"})
			return self._send(200, {"message": {"ok": 1, "app": "autods_principal"}})
		if parsed.path.startswith("/api/resource/Company/"):
			return self._send(404, {"exc": "DocType Company not found"})
		if parsed.path.startswith("/api/resource/Make"):
			return self._send(200, {"data": [{"name": "TOY", "code": "TOY", "description": "Toyota"}]})
		return self._send(404, {"exc": "missing"})

	def do_POST(self):
		parsed = urlparse(self.path)
		if parsed.path != "/api/method/autods_principal.principal.integration.receive_export":
			return self._send(404, {"exc": "missing"})
		if not _auth_ok(self.headers.get("Authorization"), PRINCIPAL_KEY, PRINCIPAL_SECRET):
			return self._send(401, {"exc": "auth"})
		payload = self._read_json()
		try:
			inspected = inspect_export_payload(payload, dealer_site="dealer.test", allow_empty=True)
		except Exception as exc:
			return self._send(417, {"exc": str(exc)})
		accepted = 0
		rejected = []
		for row in inspected["deliveries"]:
			PRINCIPAL.deliveries[row["name"]] = row
			accepted += 1
		for row in inspected["claims"]:
			chassis = row.get("vehicle_chassis_number")
			has_delivery = any(item.get("chassis_number") == chassis for item in PRINCIPAL.deliveries.values())
			if not has_delivery:
				rejected.append({"raw_line": row["name"], "reason": "On AutoDS claim has no accepted retail delivery."})
				continue
			PRINCIPAL.claims[row["name"]] = row
			accepted += 1
		result = {"accepted": accepted, "rejected": len(rejected), "exceptions": rejected}
		if rejected:
			return self._send(417, {"exc": rejected[0]["reason"], "message": result})
		return self._send(200, {"message": result})


def _serve(handler, port, cert, key):
	httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
	ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
	ctx.load_cert_chain(cert, key)
	httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
	thread = threading.Thread(target=httpd.serve_forever, daemon=True)
	thread.start()
	return httpd


class TestSiteIntegration(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.tmpdir = tempfile.TemporaryDirectory()
		cls.cert = str(Path(cls.tmpdir.name) / "cert.pem")
		cls.key = str(Path(cls.tmpdir.name) / "key.pem")
		os.system(
			"openssl req -x509 -newkey rsa:2048 -keyout {key} -out {cert} -days 1 -nodes "
			"-subj '/CN=127.0.0.1' -addext 'subjectAltName=IP:127.0.0.1,DNS:localhost' "
			">/dev/null 2>&1".format(key=cls.key, cert=cls.cert)
		)
		os.environ["SSL_CERT_FILE"] = cls.cert
		cls.dealer = _serve(DealerHandler, 8444, cls.cert, cls.key)
		cls.principal = _serve(PrincipalHandler, 8443, cls.cert, cls.key)
		cls.dealer_conn = {
			"autods_url": "https://127.0.0.1:8444",
			"api_key": DEALER_KEY,
			"api_secret": DEALER_SECRET,
		}

	@classmethod
	def tearDownClass(cls):
		cls.dealer.shutdown()
		cls.principal.shutdown()
		cls.tmpdir.cleanup()

	def setUp(self):
		STATE.fail_next = 0
		STATE.decisions.clear()
		STATE.targets.clear()
		PRINCIPAL.deliveries.clear()
		PRINCIPAL.claims.clear()

	def test_principal_login_pull_and_writeback(self):
		self.assertEqual(logged_user(self.dealer_conn), "dealer.api@example.com")
		payload = fetch_export(self.dealer_conn)
		inspected = inspect_export_payload(payload, dealer_site="dealer.test")
		self.assertEqual(inspected["deliveries"][0]["name"], "VDN-1")
		self.assertEqual(inspected["claims"][0]["name"], "WC-1")
		decision = post_inbound(
			self.dealer_conn,
			{"kind": "decision", "dealer_document_reference": "WC-1", "decision": "Accepted"},
		)
		self.assertEqual(decision, "Accepted")
		self.assertEqual(STATE.decisions["WC-1"], "Accepted")
		target = post_inbound(self.dealer_conn, {"kind": "target", "vehicle_make": "TOY", "quantity": 4})
		self.assertEqual(target, "PT-1")
		self.assertEqual(STATE.targets["TOY"], 4)

	def test_retry_recovers_from_temporary_dealer_error(self):
		STATE.fail_next = 2
		self.assertEqual(logged_user(self.dealer_conn), "dealer.api@example.com")

	def test_bad_dealer_secret_is_rejected(self):
		bad = dict(self.dealer_conn)
		bad["api_secret"] = "wrong-secret"
		with self.assertRaises(PrincipalError) as caught:
			logged_user(bad)
		self.assertNotIn("wrong-secret", str(caught.exception))
		self.assertNotIn(DEALER_SECRET, str(caught.exception))

	def test_autods_client_against_principal_when_available(self):
		autods_path = os.environ.get("AUTODS_PATH", "/tmp/autods")
		if not Path(autods_path, "autods", "principal_management", "principal_remote.py").exists():
			self.skipTest("AutoDS app is not available")
		if autods_path not in sys.path:
			sys.path.insert(0, autods_path)
		from autods.principal_management.principal_export_rules import (
			PING_METHOD,
			export_payload,
		)
		from autods.principal_management.principal_remote import logged_user as autods_login
		from autods.principal_management.principal_remote import remote_company_exists, remote_request
		from autods.principal_management.principal_sync_rules import PrincipalSyncError

		try:
			from autods.principal_management.principal_export_rules import (
				connect_requires_remote_company,
				require_accepted_receive,
			)
		except ImportError:
			connect_requires_remote_company = None
			require_accepted_receive = None

		conn = {
			"remote_url": "https://127.0.0.1:8443",
			"api_key": PRINCIPAL_KEY,
			"api_secret": PRINCIPAL_SECRET,
			"remote_company": "Principal Motors",
		}
		self.assertEqual(autods_login(conn), "principal.api@example.com")
		ping = remote_request(conn, "GET", f"/api/method/{PING_METHOD}")
		self.assertEqual(ping["message"]["app"], "autods_principal")
		# Principal has no Company DocType. Updated AutoDS Connect skips that lookup.
		self.assertFalse(remote_company_exists(conn))
		if connect_requires_remote_company:
			self.assertFalse(connect_requires_remote_company(ping))
		delivery = {
			"name": "VDN-1",
			"docstatus": 1,
			"posting_date": "2026-02-01",
			"chassis_number": "CHS1",
			"vehicle_unit": "CHS1",
			"make": "TOY",
		}
		claim = {
			"name": "WC-1",
			"docstatus": 1,
			"repair_order": "RO-1",
			"vehicle_unit": "CHS1",
			"vehicle_chassis_number": "CHS1",
			"failure_date": "2026-03-01",
			"odometer": "1200",
			"coverage": "Standard",
			"campaign": "",
			"failed_part_return": 0,
		}
		sent = remote_request(
			conn,
			"POST",
			"/api/method/autods_principal.principal.integration.receive_export",
			export_payload(site_identifier="dealer.test", dealer="AM", deliveries=[delivery], claims=[]),
		)
		if require_accepted_receive:
			require_accepted_receive(sent)
		self.assertEqual(sent["message"]["accepted"], 1)
		again = remote_request(
			conn,
			"POST",
			"/api/method/autods_principal.principal.integration.receive_export",
			export_payload(site_identifier="dealer.test", dealer="AM", deliveries=[delivery], claims=[]),
		)
		if require_accepted_receive:
			require_accepted_receive(again)
		self.assertEqual(again["message"]["rejected"], 0)
		self.assertEqual(len(PRINCIPAL.deliveries), 1)
		PRINCIPAL.deliveries.clear()
		with self.assertRaises(PrincipalSyncError):
			remote_request(
				conn,
				"POST",
				"/api/method/autods_principal.principal.integration.receive_export",
				export_payload(site_identifier="dealer.test", dealer="AM", deliveries=[], claims=[claim]),
			)


if __name__ == "__main__":
	unittest.main()
