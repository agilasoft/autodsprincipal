# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Server-side HTTPS client for a Network Dealer AutoDS site.

This module does not sync records, schedule jobs, or create remote users.
"""

from __future__ import annotations

from urllib.parse import quote

from autods_principal.integrations.https_transport import (
	MAX_RESPONSE_BYTES,
	HardenedHTTPSTransport,
	default_transport,
	is_blocked_ip,
	parse_json_body,
	redact_secrets,
	resolve_public_addresses,
	sanitize_payload,
)
from autods_principal.rules import (
	PrincipalError,
	clean,
	credentials_bound_to,
	derive_api_base_url,
	normalize_site_host,
)

PING_PATH = "/api/method/ping"
LOGGED_USER_PATH = "/api/method/frappe.auth.get_logged_user"
COMPANY_PATH = "/api/resource/Company/"
ALLOWED_PATHS = (PING_PATH, LOGGED_USER_PATH)


def _assert_fixed_path(path):
	text = clean(path)
	if not text.startswith("/"):
		raise PrincipalError("The connector uses fixed API paths only.", "configuration")
	if text in ALLOWED_PATHS:
		return text
	if text.startswith(COMPANY_PATH) and text != COMPANY_PATH:
		name = text[len(COMPANY_PATH) :]
		if not name or "/" in name or "?" in name or "#" in name:
			raise PrincipalError("The connector uses fixed API paths only.", "configuration")
		return text
	raise PrincipalError("The connector uses fixed API paths only.", "configuration")


def company_resource_path(company):
	name = clean(company)
	if not name:
		raise PrincipalError("Remote company is required.", "company_mapping")
	return COMPANY_PATH + quote(name, safe="")


def default_dealer_transport(hostname, path, headers, resolver=None):
	transport = HardenedHTTPSTransport(resolver=resolver)
	return transport.request_host("GET", hostname, 443, path, headers=headers)


class DealerClient:
	def __init__(
		self,
		*,
		site_identifier,
		api_key="",
		api_secret="",
		companies=None,
		transport=None,
		resolver=None,
		credential_destination="",
	):
		self.site_identifier = normalize_site_host(site_identifier)
		self.api_base_url = derive_api_base_url(self.site_identifier)
		self.api_key = api_key or ""
		self.api_secret = api_secret or ""
		self.companies = list(companies or [])
		self.transport = transport
		self.resolver = resolver
		self.credential_destination = clean(credential_destination)

	@classmethod
	def from_dealer(cls, dealer, transport=None, resolver=None):
		"""Load credentials from a Network Dealer document with get_password()."""
		key = dealer.get_password("api_key") if dealer.get("api_key") else ""
		secret = dealer.get_password("api_secret") if dealer.get("api_secret") else ""
		companies = []
		for row in dealer.get("company_map") or []:
			companies.append(
				{
					"remote_company": clean(row.get("remote_company")),
					"site_identifier": clean(row.get("site_identifier")),
				}
			)
		destination = clean(dealer.get("credential_destination"))
		return cls(
			site_identifier=dealer.get("site_identifier"),
			api_key=key or "",
			api_secret=secret or "",
			companies=companies,
			transport=transport,
			resolver=resolver,
			credential_destination=destination,
		)

	@property
	def secrets(self):
		return (self.api_key, self.api_secret)

	def ping(self):
		data = self._get(PING_PATH, authenticated=False)
		message = _string_message(data, "The dealer ping did not return pong.", "status")
		if clean(message).lower() != "pong":
			raise PrincipalError("The dealer ping did not return pong.", "status")
		return {"ok": 1, "check": "ping", "detail": "pong"}

	def get_logged_user(self):
		self._require_bound_credentials()
		data = self._get(LOGGED_USER_PATH, authenticated=True)
		user = _string_message(data, "The dealer credentials did not authenticate a user.", "auth")
		if not clean(user) or clean(user).lower() == "guest":
			raise PrincipalError("The dealer credentials did not authenticate a user.", "auth")
		return {"ok": 1, "check": "auth", "user": clean(user)}

	def verify_company(self, company, map_site_identifier=""):
		name = clean(company)
		if not name:
			raise PrincipalError("Remote company is required.", "company_mapping")
		map_site = clean(map_site_identifier)
		if map_site and normalize_site_host(map_site) != self.site_identifier:
			raise PrincipalError("A company map site identifier must match the dealer endpoint.", "company_mapping")
		self._require_bound_credentials()
		data = self._get(company_resource_path(name), authenticated=True)
		if not isinstance(data, dict):
			raise PrincipalError("The remote company response was not a JSON object.", "company_mapping")
		payload = data.get("data")
		if not isinstance(payload, dict):
			raise PrincipalError("The remote company was not found on the dealer site.", "company_mapping")
		remote_name = payload.get("name")
		if not isinstance(remote_name, str) or clean(remote_name) != name:
			raise PrincipalError("The remote company was not found on the dealer site.", "company_mapping")
		return {"ok": 1, "check": "company", "company": name}

	def test_connection(self):
		result = {
			"ok": 0,
			"status": "Failed",
			"checks": {"ping": None, "auth": None, "companies": []},
			"error": "",
			"failure_category": "",
			"auth_only": 0,
		}
		try:
			result["checks"]["ping"] = self.ping()
			result["checks"]["auth"] = self.get_logged_user()
			if not self.companies:
				result["ok"] = 1
				result["status"] = "Connected"
				result["auth_only"] = 1
				result["error"] = ""
				return sanitize_payload(result, self.secrets)
			for row in self.companies:
				company = clean(row.get("remote_company") if isinstance(row, dict) else row)
				map_site = clean(row.get("site_identifier") if isinstance(row, dict) else "")
				result["checks"]["companies"].append(self.verify_company(company, map_site))
			result["ok"] = 1
			result["status"] = "Connected"
			result["error"] = ""
		except PrincipalError as exc:
			result["ok"] = 0
			result["status"] = "Failed"
			result["failure_category"] = getattr(exc, "category", "configuration")
			result["error"] = redact_secrets(str(exc), self.secrets)
		return sanitize_payload(result, self.secrets)

	def _require_bound_credentials(self):
		if not self.api_key or not self.api_secret:
			raise PrincipalError("API Key and API Secret are required.", "auth")
		if not credentials_bound_to(self.site_identifier, self.credential_destination):
			raise PrincipalError(
				"Stored credentials are not authorized for this endpoint.",
				"authorization",
			)

	def _get(self, path, authenticated):
		path = _assert_fixed_path(path)
		headers = {"Accept": "application/json"}
		if authenticated:
			self._require_bound_credentials()
			headers["Authorization"] = f"token {self.api_key}:{self.api_secret}"
		try:
			if self.transport:
				status, response_headers, body = self.transport(self.site_identifier, path, headers)
			else:
				status, response_headers, body = default_dealer_transport(
					self.site_identifier, path, headers, resolver=self.resolver
				)
		except PrincipalError:
			raise
		except Exception:
			raise PrincipalError("The dealer site could not be reached.", "destination") from None
		if status in range(300, 400) or (response_headers or {}).get("location"):
			raise PrincipalError("The dealer site redirected to another address.", "redirect")
		if status != 200:
			raise PrincipalError("The dealer site returned an unexpected status.", "status")
		try:
			data = parse_json_body(body)
		except PrincipalError:
			raise
		except Exception:
			raise PrincipalError("The dealer response was not JSON.", "json") from None
		if len(body or b"") > MAX_RESPONSE_BYTES:
			raise PrincipalError("The dealer response exceeded the size limit.", "oversized")
		return data


def _message(data):
	if isinstance(data, dict) and "message" in data:
		return data.get("message")
	return data


def _string_message(data, error, category):
	if not isinstance(data, dict) or "message" not in data:
		raise PrincipalError(error, category)
	message = data.get("message")
	if not isinstance(message, str):
		raise PrincipalError(error, category)
	return message


# Re-export helpers used by existing tests and callers.
__all__ = [
	"DealerClient",
	"company_resource_path",
	"default_transport",
	"is_blocked_ip",
	"redact_secrets",
	"resolve_public_addresses",
	"sanitize_payload",
]
