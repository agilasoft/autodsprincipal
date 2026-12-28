# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import ast
import json
import unittest
from pathlib import Path
from unittest.mock import Mock

from autods_principal.integrations.dealer_client import (
	DealerClient,
	company_resource_path,
	is_blocked_ip,
	redact_secrets,
	resolve_public_addresses,
	sanitize_payload,
)
from autods_principal.patches.migrate_network_dealer_api_fields import (
	is_masked_secret,
	normalize_connection_status,
	plan_row_migration,
)
from autods_principal.rules import (
	PrincipalError,
	derive_api_base_url,
	evaluate_dealer,
	evaluate_dealer_connection,
	normalize_site_host,
)

ROOT = Path(__file__).resolve().parent
KEY = "test-api-key"
SECRET = "test-api-secret"


def json_response(payload, status=200, headers=None):
	body = json.dumps(payload).encode("utf-8")
	return status, headers or {}, body


class FakeTransport:
	def __init__(self, routes):
		self.routes = routes
		self.calls = []

	def __call__(self, hostname, path, headers):
		self.calls.append({"hostname": hostname, "path": path, "headers": dict(headers)})
		if path not in self.routes:
			return json_response({"exc": "missing"}, status=404)
		result = self.routes[path]
		if callable(result):
			return result(hostname, path, headers)
		return result


def connected_routes(company="North Motors"):
	encoded = company_resource_path(company)
	return {
		"/api/method/ping": json_response({"message": "pong"}),
		"/api/method/frappe.auth.get_logged_user": json_response({"message": "api.user@example.com"}),
		encoded: json_response({"data": {"name": company}}),
	}


class TestDealerConfiguration(unittest.TestCase):
	def test_hostname_is_normalized_and_https_url_is_derived(self):
		self.assertEqual(normalize_site_host("Dealer.Example"), "dealer.example")
		self.assertEqual(derive_api_base_url("Dealer.Example"), "https://dealer.example")
		values = evaluate_dealer(
			dealer_code="D1",
			legal_name="North Motors",
			participation="On AutoDS",
			status="Active",
			site_identifier="Dealer.Example",
		)
		self.assertEqual(values["site_identifier"], "dealer.example")
		self.assertEqual(values["api_base_url"], "https://dealer.example")

	def test_site_identifier_rejects_url_parts(self):
		for bad in (
			"https://dealer.example",
			"http://dealer.example",
			"dealer.example/app",
			"dealer.example?x=1",
			"dealer.example#frag",
			"user:secret@dealer.example",
			"dealer.example:443",
			"127.0.0.1",
			"::1",
		):
			with self.assertRaises(PrincipalError):
				normalize_site_host(bad)

	def test_off_autods_suspended_and_ended_cannot_enable(self):
		base = dict(
			site_identifier="dealer.example",
			enable_integration=1,
			has_api_key=True,
			has_api_secret=True,
			connection_status="Connected",
			company_map=[],
		)
		with self.assertRaises(PrincipalError):
			evaluate_dealer_connection(participation="Off AutoDS", status="Active", **base)
		with self.assertRaises(PrincipalError):
			evaluate_dealer_connection(participation="On AutoDS", status="Suspended", **base)
		with self.assertRaises(PrincipalError):
			evaluate_dealer_connection(participation="On AutoDS", status="Ended", **base)

	def test_enable_requires_credentials_and_current_success(self):
		kwargs = dict(
			participation="On AutoDS",
			status="Active",
			site_identifier="dealer.example",
			enable_integration=1,
			company_map=[],
		)
		with self.assertRaises(PrincipalError):
			evaluate_dealer_connection(
				has_api_key=False,
				has_api_secret=True,
				connection_status="Connected",
				**kwargs,
			)
		with self.assertRaises(PrincipalError):
			evaluate_dealer_connection(
				has_api_key=True,
				has_api_secret=True,
				connection_status="Not Tested",
				**kwargs,
			)
		kwargs["company_map"] = [{"remote_company": "North Motors", "site_identifier": "dealer.example"}]
		values = evaluate_dealer_connection(
			has_api_key=True,
			has_api_secret=True,
			connection_status="Connected",
			credential_destination="dealer.example",
			**kwargs,
		)
		self.assertEqual(values["enable_integration"], 1)
		self.assertEqual(values["api_base_url"], "https://dealer.example")
		with self.assertRaises(PrincipalError):
			evaluate_dealer_connection(
				has_api_key=True,
				has_api_secret=True,
				connection_status="Connected",
				credential_destination="dealer.example",
				participation="On AutoDS",
				status="Active",
				site_identifier="dealer.example",
				enable_integration=1,
				company_map=[],
			)

	def test_endpoint_or_map_change_invalidates_verification(self):
		values = evaluate_dealer_connection(
			participation="On AutoDS",
			status="Active",
			site_identifier="other.example",
			enable_integration=1,
			has_api_key=True,
			has_api_secret=True,
			connection_status="Connected",
			company_map=[{"remote_company": "North Motors", "site_identifier": "other.example"}],
			previous={
				"site_identifier": "dealer.example",
				"company_map": (("North Motors", "dealer.example"),),
				"enable_integration": 1,
			},
		)
		self.assertEqual(values["connection_status"], "Not Tested")
		self.assertEqual(values["enable_integration"], 0)

	def test_company_map_site_must_match_dealer_endpoint(self):
		with self.assertRaises(PrincipalError):
			evaluate_dealer_connection(
				participation="On AutoDS",
				status="Active",
				site_identifier="dealer.example",
				enable_integration=0,
				has_api_key=True,
				has_api_secret=True,
				connection_status="Not Tested",
				company_map=[{"remote_company": "North Motors", "site_identifier": "other.example"}],
			)

	def test_native_fields_are_password_and_hidden(self):
		payload = json.loads(
			(ROOT / "dealers" / "doctype" / "network_dealer" / "network_dealer.json").read_text(
				encoding="utf-8"
			)
		)
		fields = {field["fieldname"]: field for field in payload["fields"]}
		self.assertEqual(fields["api_connection"]["fieldtype"], "Section Break")
		self.assertEqual(fields["api_connection"]["label"], "API Connection")
		self.assertEqual(fields["api_base_url"]["read_only"], 1)
		for name in ("api_key", "api_secret"):
			self.assertEqual(fields[name]["fieldtype"], "Password")
			self.assertEqual(fields[name]["no_copy"], 1)
			self.assertEqual(fields[name]["print_hide"], 1)
			self.assertEqual(fields[name]["report_hide"], 1)
		self.assertIn("eval:doc.participation=='On AutoDS'", fields["api_connection"]["depends_on"])
		roles = {row["role"]: row for row in payload["permissions"]}
		self.assertEqual(roles["Principal Network Manager"].get("write", 0), 0)
		self.assertEqual(roles["Principal Administrator"]["write"], 1)

	def test_javascript_never_decrypts_credentials(self):
		source = (ROOT / "dealers" / "doctype" / "network_dealer" / "network_dealer.js").read_text(
			encoding="utf-8"
		)
		self.assertIn("Test Connection", source)
		self.assertNotIn("get_password", source)
		self.assertNotIn("api_secret", source)
		self.assertIn("freeze", source)
		self.assertIn("is_dirty", source)
		self.assertIn("escape_html", source)
		self.assertIn("failure_category", source)


class TestDealerConnectionClient(unittest.TestCase):
	def test_successful_connection_runs_three_checks(self):
		transport = FakeTransport(connected_routes())
		client = DealerClient(
			site_identifier="dealer.example",
			api_key=KEY,
			api_secret=SECRET,
			companies=[{"remote_company": "North Motors", "site_identifier": "dealer.example"}],
			transport=transport,
			credential_destination="dealer.example",
		)
		result = client.test_connection()
		self.assertEqual(result["ok"], 1)
		self.assertEqual(result["status"], "Connected")
		self.assertEqual(result["checks"]["ping"]["detail"], "pong")
		self.assertEqual(result["checks"]["auth"]["user"], "api.user@example.com")
		self.assertEqual(result["checks"]["companies"][0]["company"], "North Motors")
		self.assertEqual(next(call["path"] for call in transport.calls), "/api/method/ping")
		auth_headers = transport.calls[1]["headers"]
		self.assertEqual(auth_headers["Authorization"], f"token {KEY}:{SECRET}")
		self.assertNotIn("Authorization", transport.calls[0]["headers"])
		dumped = json.dumps(result)
		self.assertNotIn(KEY, dumped)
		self.assertNotIn(SECRET, dumped)

	def test_ping_alone_is_not_connected(self):
		transport = FakeTransport(
			{
				"/api/method/ping": json_response({"message": "pong"}),
				"/api/method/frappe.auth.get_logged_user": json_response({"message": "Guest"}),
			}
		)
		client = DealerClient(
			site_identifier="dealer.example",
			api_key=KEY,
			api_secret=SECRET,
			transport=transport,
			credential_destination="dealer.example",
		)
		result = client.test_connection()
		self.assertEqual(result["ok"], 0)
		self.assertEqual(result["status"], "Failed")
		self.assertTrue(result["checks"]["ping"]["ok"])
		self.assertIsNone(result["checks"]["auth"])

	def test_guest_is_rejected(self):
		transport = FakeTransport(
			{"/api/method/frappe.auth.get_logged_user": json_response({"message": "Guest"})}
		)
		client = DealerClient(
			site_identifier="dealer.example",
			api_key=KEY,
			api_secret=SECRET,
			transport=transport,
			credential_destination="dealer.example",
		)
		with self.assertRaises(PrincipalError):
			client.get_logged_user()

	def test_company_name_is_encoded(self):
		self.assertEqual(company_resource_path("North Motors"), "/api/resource/Company/North%20Motors")

	def test_redirect_is_rejected(self):
		transport = FakeTransport(
			{
				"/api/method/ping": json_response(
					{"message": "pong"}, status=302, headers={"location": "https://evil.example"}
				)
			}
		)
		client = DealerClient(site_identifier="dealer.example", transport=transport)
		with self.assertRaises(PrincipalError):
			client.ping()

	def test_results_and_errors_are_sanitized(self):
		self.assertEqual(
			redact_secrets(f"token {KEY}:{SECRET}", (KEY, SECRET)), "token [redacted]:[redacted]"
		)
		cleaned = sanitize_payload({"api_key": KEY, "nested": {"api_secret": SECRET}}, (KEY, SECRET))
		self.assertEqual(cleaned["api_key"], "[redacted]")
		self.assertEqual(cleaned["nested"]["api_secret"], "[redacted]")
		transport = FakeTransport(
			{"/api/method/ping": json_response({"message": f"failed {KEY} {SECRET}"}, status=500)}
		)
		client = DealerClient(
			site_identifier="dealer.example",
			api_key=KEY,
			api_secret=SECRET,
			transport=transport,
			credential_destination="dealer.example",
		)
		result = client.test_connection()
		dumped = json.dumps(result)
		self.assertNotIn(KEY, dumped)
		self.assertNotIn(SECRET, dumped)

	def test_client_loads_password_fields_without_returning_them(self):
		dealer = Mock()
		dealer.get.side_effect = lambda field, default=None: {
			"api_key": "*****",
			"api_secret": "*****",
			"site_identifier": "dealer.example",
			"company_map": [],
			"credential_destination": "dealer.example",
		}.get(field, default)
		dealer.get_password.side_effect = lambda field: {"api_key": KEY, "api_secret": SECRET}[field]
		client = DealerClient.from_dealer(dealer, transport=FakeTransport(connected_routes()))
		self.assertEqual(client.api_key, KEY)
		result = client.test_connection()
		self.assertNotIn(KEY, json.dumps(result))


class TestDealerSecurity(unittest.TestCase):
	def test_blocked_addresses(self):
		for address in (
			"127.0.0.1",
			"10.0.0.1",
			"192.168.1.1",
			"172.16.0.1",
			"169.254.169.254",
			"0.0.0.0",
			"::1",
			"fc00::1",
			"fe80::1",
		):
			self.assertTrue(is_blocked_ip(address), address)
		self.assertFalse(is_blocked_ip("1.1.1.1"))

	def test_dns_must_resolve_to_public_addresses(self):
		def public(host, port, type=0):
			return [(0, 0, 0, "", ("1.1.1.1", 443))]

		def loopback(host, port, type=0):
			return [(0, 0, 0, "", ("127.0.0.1", 443))]

		def mixed(host, port, type=0):
			return [
				(0, 0, 0, "", ("1.1.1.1", 443)),
				(0, 0, 0, "", ("10.0.0.8", 443)),
			]

		self.assertEqual(resolve_public_addresses("dealer.example", resolver=public), ["1.1.1.1"])
		with self.assertRaises(PrincipalError):
			resolve_public_addresses("dealer.example", resolver=loopback)
		with self.assertRaises(PrincipalError):
			resolve_public_addresses("dealer.example", resolver=mixed)

	def test_connector_does_not_import_subprocess_or_disable_tls(self):
		for relative in (("integrations", "dealer_client.py"), ("integrations", "https_transport.py")):
			source = (ROOT.joinpath(*relative)).read_text(encoding="utf-8")
			tree = ast.parse(source)
			imported = []
			for node in ast.walk(tree):
				if isinstance(node, ast.Import):
					imported.extend(alias.name.split(".")[0] for alias in node.names)
				elif isinstance(node, ast.ImportFrom) and node.module:
					imported.append(node.module.split(".")[0])
			self.assertNotIn("subprocess", imported)
			self.assertNotIn("frappe", imported)
			self.assertNotIn("verify=False", source)
			self.assertNotIn("ssl._create_unverified_context", source)
			self.assertNotRegex(source, r"\bAM\b")
			self.assertNotIn("autods.s.frappe.cloud", source)
		transport = (ROOT / "integrations" / "https_transport.py").read_text(encoding="utf-8")
		self.assertIn("ssl.create_default_context", transport)
		self.assertIn("http.client", transport)

	def test_fixed_paths_only(self):
		client = DealerClient(site_identifier="dealer.example", transport=FakeTransport({}))
		with self.assertRaises(PrincipalError):
			client._get("/api/method/frappe.client.get_list", authenticated=True)


class TestDealerMigration(unittest.TestCase):
	def test_maps_custom_fields_without_enabling_or_overwriting(self):
		native = {
			"api_base_url": "",
			"api_key": "",
			"api_secret": "",
			"enable_integration": 0,
			"connection_status": "",
			"last_connection_test": None,
			"last_successful_sync": None,
			"last_connection_error": "",
		}
		custom = {
			"custom_api_key": "*****",
			"custom_api_secret": "*****",
			"custom_enable_integration": 1,
			"custom_connection_status": "Not Tested (Authenticated)",
			"custom_last_connection_error": "old",
		}
		secrets = {"custom_api_key": KEY, "custom_api_secret": SECRET}

		def decrypt(name):
			return secrets.get(name, "")

		updates, conflicts = plan_row_migration(native, custom, decrypt)
		self.assertEqual(updates["api_key"], KEY)
		self.assertEqual(updates["api_secret"], SECRET)
		self.assertEqual(updates["connection_status"], "Not Tested")
		self.assertEqual(updates["enable_integration"], 0)
		self.assertEqual(updates["last_connection_error"], "old")
		self.assertEqual(conflicts, [])

	def test_does_not_overwrite_native_values_or_copy_masks(self):
		native = {
			"api_key": "already-set",
			"api_secret": "already-secret",
			"connection_status": "Failed",
			"enable_integration": 0,
			"last_connection_error": "kept",
		}
		custom = {
			"custom_api_key": "*****",
			"custom_connection_status": "Connected",
			"custom_last_connection_error": "legacy",
		}
		updates, conflicts = plan_row_migration(
			native,
			custom,
			lambda name: "*****",
			decrypt_native=lambda field: native.get(field),
		)
		self.assertNotIn("api_key", updates)
		self.assertNotIn("connection_status", updates)
		self.assertNotEqual(updates.get("last_connection_error"), "legacy")
		self.assertEqual(conflicts, [])
		self.assertTrue(is_masked_secret("*****"))
		self.assertEqual(normalize_connection_status("Not Tested (Authenticated)"), "Not Tested")

	def test_obsolete_legacy_columns_do_not_invalidate_native_connected_config(self):
		native = {
			"api_key": KEY,
			"api_secret": SECRET,
			"connection_status": "Connected",
			"enable_integration": 1,
			"last_connection_error": "",
		}
		custom = {
			"custom_api_key": "",
			"custom_api_secret": "",
			"custom_connection_status": "",
			"custom_enable_integration": 0,
		}
		updates, conflicts = plan_row_migration(
			native,
			custom,
			lambda name: "",
			decrypt_native=lambda field: native.get(field),
		)
		self.assertEqual(updates, {})
		self.assertEqual(conflicts, [])

	def test_mixed_source_pair_keeps_native_and_flags_conflict(self):
		native = {"api_key": KEY, "api_secret": "", "connection_status": "Not Tested", "enable_integration": 0}
		custom = {"custom_api_secret": "*****"}
		updates, conflicts = plan_row_migration(
			native,
			custom,
			lambda name: SECRET,
			decrypt_native=lambda field: KEY if field == "api_key" else None,
		)
		self.assertNotIn("api_secret", updates)
		self.assertIn("api_secret", conflicts)

	def test_historical_connected_status_is_invalidated(self):
		updates, _conflicts = plan_row_migration(
			{"connection_status": "", "enable_integration": 0},
			{"custom_connection_status": "Connected"},
			lambda name: "",
		)
		self.assertEqual(updates["connection_status"], "Not Tested")
		self.assertEqual(updates["enable_integration"], 0)

	def test_masked_native_column_is_not_proof_credentials_are_absent(self):
		native = {"api_key": "*****", "api_secret": "*****", "connection_status": "Not Tested", "enable_integration": 0}
		custom = {"custom_api_key": "*****", "custom_api_secret": "*****"}
		updates, conflicts = plan_row_migration(
			native,
			custom,
			lambda name: "legacy-secret",
			decrypt_native=lambda field: KEY if field == "api_key" else SECRET,
		)
		self.assertNotIn("api_key", updates)
		self.assertNotIn("api_secret", updates)
		self.assertEqual(conflicts, ["api_key", "api_secret"])

	def test_corrective_patch_is_registered(self):
		patches = (ROOT / "patches.txt").read_text(encoding="utf-8")
		self.assertIn("correct_network_dealer_api_fields", patches)
		self.assertIn("finalize_network_dealer_connectivity", patches)
		source = (ROOT / "patches" / "correct_network_dealer_api_fields.py").read_text(encoding="utf-8")
		self.assertIn("corrective=True", source)
		self.assertNotRegex(source, r"\bAM\b")

	def test_patch_is_safe_when_custom_fields_are_absent(self):
		source = (ROOT / "patches" / "migrate_network_dealer_api_fields.py").read_text(encoding="utf-8")
		self.assertIn("custom_api_key", source)
		self.assertIn("get_decrypted_password", source)
		self.assertIn("set_encrypted_password", source)
		self.assertNotRegex(source, r"\bAM\b")
		patches = (ROOT / "patches.txt").read_text(encoding="utf-8")
		self.assertIn("[post_model_sync]", patches)
		self.assertIn("migrate_network_dealer_api_fields", patches)


class TestConnectionRules(unittest.TestCase):
	def test_password_save_lifecycle(self):
		from autods_principal.rules import password_save_action

		self.assertEqual(password_save_action("*****", True), "unchanged")
		self.assertEqual(password_save_action("new-secret", True), "replaced")
		self.assertEqual(password_save_action("", True), "removed")
		self.assertEqual(password_save_action("", False), "unchanged")

	def test_suspend_reactivate_and_participation_invalidate(self):
		previous = {
			"site_identifier": "dealer.example",
			"company_map": (("North Motors", "dealer.example"),),
			"enable_integration": 1,
			"connection_status": "Connected",
			"participation": "On AutoDS",
			"status": "Active",
		}
		suspended = evaluate_dealer_connection(
			participation="On AutoDS",
			status="Suspended",
			site_identifier="dealer.example",
			enable_integration=1,
			has_api_key=True,
			has_api_secret=True,
			connection_status="Connected",
			company_map=[{"remote_company": "North Motors", "site_identifier": "dealer.example"}],
			previous=previous,
			credential_destination="dealer.example",
		)
		self.assertEqual(suspended["connection_status"], "Not Tested")
		self.assertEqual(suspended["enable_integration"], 0)
		reactivated = evaluate_dealer_connection(
			participation="On AutoDS",
			status="Active",
			site_identifier="dealer.example",
			enable_integration=0,
			has_api_key=True,
			has_api_secret=True,
			connection_status="Connected",
			company_map=[{"remote_company": "North Motors", "site_identifier": "dealer.example"}],
			previous={**previous, "status": "Suspended", "enable_integration": 0},
			credential_destination="dealer.example",
		)
		self.assertEqual(reactivated["connection_status"], "Not Tested")

	def test_auth_only_connected_cannot_enable_without_company_map(self):
		transport = FakeTransport(
			{
				"/api/method/ping": json_response({"message": "pong"}),
				"/api/method/frappe.auth.get_logged_user": json_response({"message": "api.user@example.com"}),
			}
		)
		client = DealerClient(
			site_identifier="dealer.example",
			api_key=KEY,
			api_secret=SECRET,
			transport=transport,
			credential_destination="dealer.example",
		)
		result = client.test_connection()
		self.assertEqual(result["ok"], 1)
		self.assertEqual(result["status"], "Connected")
		self.assertEqual(result["auth_only"], 1)

	def test_guest_and_non_string_identities_are_rejected(self):
		for message in ("Guest", "", None, 12, {"user": "api"}):
			transport = FakeTransport(
				{"/api/method/frappe.auth.get_logged_user": json_response({"message": message})}
			)
			client = DealerClient(
				site_identifier="dealer.example",
				api_key=KEY,
				api_secret=SECRET,
				transport=transport,
				credential_destination="dealer.example",
			)
			with self.assertRaises(PrincipalError):
				client.get_logged_user()

	def test_credentials_are_not_sent_to_a_new_destination(self):
		transport = FakeTransport(connected_routes())
		client = DealerClient(
			site_identifier="other.example",
			api_key=KEY,
			api_secret=SECRET,
			credential_destination="dealer.example",
			transport=transport,
		)
		with self.assertRaises(PrincipalError) as caught:
			client.get_logged_user()
		self.assertEqual(caught.exception.category, "authorization")
		self.assertEqual(transport.calls, [])

	def test_missing_destination_does_not_send_credentials(self):
		transport = FakeTransport(connected_routes())
		client = DealerClient(
			site_identifier="dealer.example",
			api_key=KEY,
			api_secret=SECRET,
			transport=transport,
		)
		with self.assertRaises(PrincipalError) as caught:
			client.get_logged_user()
		self.assertEqual(caught.exception.category, "authorization")
		self.assertEqual(transport.calls, [])

	def test_partial_replace_after_endpoint_change_does_not_rebind(self):
		from autods_principal.rules import next_credential_destination

		destination = next_credential_destination(
			current_endpoint="other.example",
			previous_endpoint="dealer.example",
			previous_destination="dealer.example",
			key_action="replaced",
			secret_action="unchanged",
			key_present=True,
			secret_present=True,
		)
		self.assertEqual(destination, "dealer.example")
		transport = FakeTransport(connected_routes())
		client = DealerClient(
			site_identifier="other.example",
			api_key="rotated-key",
			api_secret=SECRET,
			credential_destination=destination,
			transport=transport,
		)
		with self.assertRaises(PrincipalError) as caught:
			client.get_logged_user()
		self.assertEqual(caught.exception.category, "authorization")
		self.assertEqual(transport.calls, [])

	def test_same_endpoint_rotation_of_one_credential_stays_bound(self):
		from autods_principal.rules import next_credential_destination

		destination = next_credential_destination(
			current_endpoint="dealer.example",
			previous_endpoint="dealer.example",
			previous_destination="dealer.example",
			key_action="replaced",
			secret_action="unchanged",
			key_present=True,
			secret_present=True,
		)
		self.assertEqual(destination, "dealer.example")

	def test_both_credentials_required_to_authorize_a_new_endpoint(self):
		from autods_principal.rules import next_credential_destination

		destination = next_credential_destination(
			current_endpoint="other.example",
			previous_endpoint="dealer.example",
			previous_destination="dealer.example",
			key_action="replaced",
			secret_action="replaced",
			key_present=True,
			secret_present=True,
		)
		self.assertEqual(destination, "other.example")

	def test_dealer_connection_partial_replace_does_not_rebind(self):
		from autods_principal.rules import next_credential_destination

		destination = next_credential_destination(
			current_endpoint="https://other.example",
			previous_endpoint="https://dealer.example",
			previous_destination="https://dealer.example",
			key_action="replaced",
			secret_action="unchanged",
			key_present=True,
			secret_present=True,
		)
		self.assertEqual(destination, "https://dealer.example")


class TestHardenedTransport(unittest.TestCase):
	def test_parse_json_rejects_utf8_depth_and_non_json(self):
		from autods_principal.integrations.https_transport import parse_json_body

		with self.assertRaises(PrincipalError) as utf:
			parse_json_body(b"\xff\xfe")
		self.assertEqual(utf.exception.category, "encoding")
		with self.assertRaises(PrincipalError) as bad:
			parse_json_body(b"not-json")
		self.assertEqual(bad.exception.category, "json")
		nested = {"a": 1}
		for _ in range(40):
			nested = {"a": nested}
		with self.assertRaises(PrincipalError) as deep:
			parse_json_body(json.dumps(nested).encode("utf-8"))
		self.assertEqual(deep.exception.category, "json")
		from autods_principal.integrations.https_transport import parse_json_body as parse_export

		kept = parse_export(b'{"chassis":"deal-key-inside-value"}')
		self.assertEqual(kept["chassis"], "deal-key-inside-value")

	def test_auth_header_validation(self):
		from autods_principal.integrations.https_transport import validate_auth_header

		self.assertEqual(validate_auth_header("token abc:xyz"), "token abc:xyz")
		for bad in ("Bearer abc", "token abc", "token :xyz", "token abc:xyz\r\nX: 1"):
			with self.assertRaises(PrincipalError):
				validate_auth_header(bad)

	def test_private_destinations_and_rebinding_inputs(self):
		from autods_principal.integrations.https_transport import parse_https_endpoint

		with self.assertRaises(PrincipalError):
			parse_https_endpoint("https://127.0.0.1")
		with self.assertRaises(PrincipalError):
			parse_https_endpoint("http://dealer.example")
		with self.assertRaises(PrincipalError):
			parse_https_endpoint("https://dealer.example:abc")
		with self.assertRaises(PrincipalError):
			parse_https_endpoint("https://dealer.example:99999")

		def rebound(host, port, type=0):
			return [(0, 0, 0, "", ("1.1.1.1", 443))]

		self.assertEqual(resolve_public_addresses("dealer.example", resolver=rebound), ["1.1.1.1"])


class TestLocalTLSTransport(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		from autods_principal.test_https_harness import HTTPSHarness

		cls.harness = HTTPSHarness()
		cls.harness.start()

	@classmethod
	def tearDownClass(cls):
		cls.harness.stop()

	def test_tls_hostname_and_public_policy(self):
		from autods_principal.integrations.https_transport import HardenedHTTPSTransport

		blocked = HardenedHTTPSTransport(resolver=self.harness.resolver, allow_private=False)
		with self.assertRaises(PrincipalError) as caught:
			blocked.request_host("GET", "dealer.test", self.harness.port, "/api/method/ping")
		self.assertEqual(caught.exception.category, "destination")
		allowed = HardenedHTTPSTransport(resolver=self.harness.resolver, allow_private=True)
		status, _headers, body = allowed.request_host(
			"GET",
			"dealer.test",
			self.harness.port,
			"/api/method/ping",
			headers={"Accept": "application/json"},
		)
		self.assertEqual(status, 200)
		self.assertIn(b"pong", body)

	def test_hostname_mismatch_fails_tls(self):
		from autods_principal.integrations.https_transport import HardenedHTTPSTransport

		allowed = HardenedHTTPSTransport(resolver=self.harness.resolver, allow_private=True)
		with self.assertRaises(PrincipalError) as caught:
			allowed.request_host("GET", "other.test", self.harness.port, "/api/method/ping")
		self.assertEqual(caught.exception.category, "tls")

	def test_malformed_incomplete_and_oversized_responses(self):
		from autods_principal.integrations.https_transport import HardenedHTTPSTransport

		allowed = HardenedHTTPSTransport(
			resolver=self.harness.resolver,
			allow_private=True,
			deadline_seconds=5,
		)
		self.harness.mode = "malformed"
		with self.assertRaises(PrincipalError) as framing:
			allowed.request_host("GET", "dealer.test", self.harness.port, "/api/method/ping")
		self.assertIn(framing.exception.category, {"framing", "incomplete", "destination"})
		self.harness.mode = "incomplete"
		with self.assertRaises(PrincipalError) as incomplete:
			allowed.request_host("GET", "dealer.test", self.harness.port, "/api/method/ping")
		self.assertIn(incomplete.exception.category, {"incomplete", "framing"})
		self.harness.mode = "oversized"
		with self.assertRaises(PrincipalError) as oversized:
			allowed.request_host("GET", "dealer.test", self.harness.port, "/api/method/ping")
		self.assertEqual(oversized.exception.category, "oversized")
		self.harness.mode = "ok"

	def test_deadline(self):
		from autods_principal.integrations.https_transport import HardenedHTTPSTransport

		self.harness.mode = "slow"
		allowed = HardenedHTTPSTransport(
			resolver=self.harness.resolver,
			allow_private=True,
			connect_timeout=1,
			read_timeout=1,
			deadline_seconds=1,
		)
		with self.assertRaises(PrincipalError) as caught:
			allowed.request_host("GET", "dealer.test", self.harness.port, "/api/method/ping")
		self.assertEqual(caught.exception.category, "timeout")
		self.harness.mode = "ok"

	def test_deadline_is_independent_of_inactivity_timeout(self):
		from autods_principal.integrations.https_transport import HardenedHTTPSTransport

		self.harness.mode = "drip"
		allowed = HardenedHTTPSTransport(
			resolver=self.harness.resolver,
			allow_private=True,
			connect_timeout=5,
			read_timeout=5,
			deadline_seconds=1,
		)
		started = __import__("time").monotonic()
		with self.assertRaises(PrincipalError) as caught:
			allowed.request_host("GET", "dealer.test", self.harness.port, "/api/method/ping")
		elapsed = __import__("time").monotonic() - started
		self.assertEqual(caught.exception.category, "timeout")
		self.assertLess(elapsed, 2.5)
		self.harness.mode = "ok"

	def test_inactivity_timeout_can_fire_before_deadline(self):
		from autods_principal.integrations.https_transport import HardenedHTTPSTransport

		self.harness.mode = "slow"
		allowed = HardenedHTTPSTransport(
			resolver=self.harness.resolver,
			allow_private=True,
			connect_timeout=5,
			read_timeout=1,
			deadline_seconds=8,
		)
		with self.assertRaises(PrincipalError) as caught:
			allowed.request_host("GET", "dealer.test", self.harness.port, "/api/method/ping")
		self.assertEqual(caught.exception.category, "timeout")
		self.harness.mode = "ok"

	def test_conflicting_framing_and_nested_json(self):
		from autods_principal.integrations.https_transport import HardenedHTTPSTransport, parse_json_body

		allowed = HardenedHTTPSTransport(
			resolver=self.harness.resolver,
			allow_private=True,
			deadline_seconds=5,
		)
		self.harness.mode = "conflict-length"
		with self.assertRaises(PrincipalError) as conflict:
			allowed.request_host("GET", "dealer.test", self.harness.port, "/api/method/ping")
		self.assertIn(conflict.exception.category, {"framing", "incomplete", "destination"})
		self.harness.mode = "invalid-length"
		with self.assertRaises(PrincipalError) as invalid:
			allowed.request_host("GET", "dealer.test", self.harness.port, "/api/method/ping")
		self.assertIn(invalid.exception.category, {"framing", "incomplete", "destination"})
		self.harness.mode = "te-and-length"
		with self.assertRaises(PrincipalError) as ambiguous:
			allowed.request_host("GET", "dealer.test", self.harness.port, "/api/method/ping")
		self.assertIn(ambiguous.exception.category, {"framing", "incomplete", "destination", "json"})
		self.harness.mode = "nested"
		status, _headers, body = allowed.request_host(
			"GET", "dealer.test", self.harness.port, "/api/method/ping"
		)
		self.assertEqual(status, 200)
		with self.assertRaises(PrincipalError) as nested:
			parse_json_body(body)
		self.assertEqual(nested.exception.category, "json")
		self.harness.mode = "ok"

	def test_redirect_does_not_forward_credentials(self):
		from autods_principal.integrations.https_transport import HardenedHTTPSTransport

		self.harness.mode = "redirect"
		allowed = HardenedHTTPSTransport(resolver=self.harness.resolver, allow_private=True)
		with self.assertRaises(PrincipalError) as caught:
			allowed.request_host(
				"GET",
				"dealer.test",
				self.harness.port,
				"/api/method/frappe.auth.get_logged_user",
				headers={"Authorization": f"token {KEY}:{SECRET}", "Accept": "application/json"},
			)
		self.assertEqual(caught.exception.category, "redirect")
		self.harness.mode = "ok"

	def test_proxy_environment_cannot_reroute_auth_requests(self):
		import os

		from autods_principal.integrations.https_transport import HardenedHTTPSTransport

		previous = {name: os.environ.get(name) for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY")}
		os.environ["HTTPS_PROXY"] = "http://127.0.0.1:1"
		os.environ["https_proxy"] = "http://127.0.0.1:1"
		os.environ["HTTP_PROXY"] = "http://127.0.0.1:1"
		try:
			allowed = HardenedHTTPSTransport(resolver=self.harness.resolver, allow_private=True)
			status, _headers, body = allowed.request_host(
				"GET",
				"dealer.test",
				self.harness.port,
				"/api/method/frappe.auth.get_logged_user",
				headers={"Authorization": f"token {KEY}:{SECRET}", "Accept": "application/json"},
			)
			self.assertEqual(status, 200)
			self.assertIn(b"api.user@example.com", body)
		finally:
			for name, value in previous.items():
				if value is None:
					os.environ.pop(name, None)
				else:
					os.environ[name] = value

	def test_socket_peer_mismatch_is_rejected(self):
		from autods_principal.integrations.https_transport import HardenedHTTPSTransport

		allowed = HardenedHTTPSTransport(
			resolver=self.harness.resolver,
			allow_private=True,
			peer_name=lambda sock: "8.8.8.8",
		)
		with self.assertRaises(PrincipalError) as caught:
			allowed.request_host("GET", "dealer.test", self.harness.port, "/api/method/ping")
		self.assertEqual(caught.exception.category, "destination")


if __name__ == "__main__":
	unittest.main()
