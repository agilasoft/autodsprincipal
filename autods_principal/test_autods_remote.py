# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import ast
import unittest
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError, URLError

from autods_principal.autods_remote import parse_row_list, redact_secrets, remote_request, require_https_url
from autods_principal.rules import PrincipalError

ROOT = Path(__file__).resolve().parent


class TestAutoDSRemote(unittest.TestCase):
	def test_https_helper_does_not_import_frappe(self):
		source = (ROOT / "autods_remote.py").read_text(encoding="utf-8")
		tree = ast.parse(source)
		imported = []
		for node in ast.walk(tree):
			if isinstance(node, ast.Import):
				imported.extend(alias.name.split(".")[0] for alias in node.names)
			elif isinstance(node, ast.ImportFrom) and node.module:
				imported.append(node.module.split(".")[0])
		self.assertNotIn("frappe", imported)

	def test_https_url_has_no_path_query_or_credentials(self):
		self.assertEqual(require_https_url("https://dealer.example"), "https://dealer.example")
		self.assertEqual(require_https_url("https://dealer.example/"), "https://dealer.example")
		with self.assertRaises(PrincipalError):
			require_https_url("https://dealer.example:abc")
		for bad in (
			"http://dealer.example",
			"https://dealer.example/app",
			"https://dealer.example?x=1",
			"https://user:secret@dealer.example",
			"https://127.0.0.1",
		):
			with self.assertRaises(PrincipalError):
				require_https_url(bad)

	def test_missing_destination_is_rejected_before_http(self):
		with self.assertRaises(PrincipalError) as caught:
			remote_request(
				{
					"autods_url": "https://dealer.example",
					"api_key": "k",
					"api_secret": "s",
				},
				"GET",
				"/api/method/frappe.auth.get_logged_user",
				opener=object(),
			)
		self.assertEqual(caught.exception.category, "authorization")

	def test_unbound_credentials_are_rejected_before_http(self):
		with self.assertRaises(PrincipalError) as caught:
			remote_request(
				{
					"autods_url": "https://dealer.example",
					"api_key": "k",
					"api_secret": "s",
					"credential_destination": "https://other.example",
				},
				"GET",
				"/api/method/frappe.auth.get_logged_user",
				opener=object(),
			)
		self.assertEqual(caught.exception.category, "authorization")

	def test_row_lists_accept_json_strings(self):
		self.assertEqual(parse_row_list('[{"name": "VDN-1"}]', "Deliveries"), [{"name": "VDN-1"}])
		self.assertEqual(parse_row_list([{"name": "WC-1"}], "Claims"), [{"name": "WC-1"}])
		self.assertEqual(parse_row_list(None, "Claims"), [])

	def test_secrets_are_redacted(self):
		self.assertEqual(
			redact_secrets("token abc:xyz failed", ("abc", "xyz")),
			"token [redacted]:[redacted] failed",
		)

	def test_transient_errors_are_retried(self):
		calls = {"count": 0}

		class FakeResponse:
			def read(self):
				return b'{"message": "dealer.api@example.com"}'

			def __enter__(self):
				return self

			def __exit__(self, exc_type, exc, tb):
				return False

		class FakeOpener:
			def open(self, request, timeout=30):
				calls["count"] += 1
				if calls["count"] < 3:
					raise URLError("temporary failure")
				return FakeResponse()

		delays = []
		data = remote_request(
			{
				"autods_url": "https://dealer.example",
				"api_key": "k",
				"api_secret": "s",
				"credential_destination": "https://dealer.example",
			},
			"GET",
			"/api/method/frappe.auth.get_logged_user",
			opener=FakeOpener(),
			sleeper=delays.append,
		)
		self.assertEqual(data["message"], "dealer.api@example.com")
		self.assertEqual(calls["count"], 3)
		self.assertEqual(len(delays), 2)

	def test_retries_share_one_absolute_deadline(self):
		import time

		from autods_principal.integrations.https_transport import new_deadline

		class SlowTransport:
			def request(self, method, url, path, headers=None, body=None, deadline=None):
				time.sleep(0.4)
				raise __import__("autods_principal.rules", fromlist=["PrincipalError"]).PrincipalError(
					"The dealer site could not be reached.", "destination"
				)

		started = time.monotonic()
		with self.assertRaises(PrincipalError) as caught:
			remote_request(
				{
					"autods_url": "https://dealer.example",
					"api_key": "k",
					"api_secret": "s",
					"credential_destination": "https://dealer.example",
					"deadline": new_deadline(0.5),
				},
				"GET",
				"/api/method/frappe.auth.get_logged_user",
				transport=SlowTransport(),
				sleeper=lambda delay: time.sleep(delay),
			)
		self.assertEqual(caught.exception.category, "timeout")
		self.assertLess(time.monotonic() - started, 1.5)

	def test_auth_errors_are_not_retried(self):
		calls = {"count": 0}

		class FakeOpener:
			def open(self, request, timeout=30):
				calls["count"] += 1
				raise HTTPError(
					"https://dealer.example/api/method/frappe.auth.get_logged_user",
					401,
					"auth",
					hdrs=None,
					fp=BytesIO(b'{"exc":"auth"}'),
				)

		with self.assertRaises(PrincipalError):
			remote_request(
				{
					"autods_url": "https://dealer.example",
					"api_key": "k",
					"api_secret": "s",
					"credential_destination": "https://dealer.example",
				},
				"GET",
				"/api/method/frappe.auth.get_logged_user",
				opener=FakeOpener(),
				sleeper=lambda delay: None,
			)
		self.assertEqual(calls["count"], 1)


if __name__ == "__main__":
	unittest.main()
