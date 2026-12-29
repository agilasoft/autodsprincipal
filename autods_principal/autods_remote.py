# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""HTTPS calls to a dealer AutoDS site. This module does not import Frappe."""

from __future__ import annotations

import json
import time
from urllib.parse import quote, urlparse

from autods_principal.integrations.https_transport import (
	ABSOLUTE_DEADLINE,
	HardenedHTTPSTransport,
	new_deadline,
	parse_https_endpoint,
	parse_json_body,
	redact_secrets,
	remaining_timeout,
	sanitize_payload,
)
from autods_principal.rules import PrincipalError, clean, credentials_bound_to, normalize_site_host

EXPORT_METHOD = "autods.principal_management.principal_export.get_export"
DIAGNOSTICS_METHOD = "autods.principal_management.principal_export.get_export_diagnostics"
INBOUND_METHOD = "autods.principal_management.principal_inbound.receive"
LOGIN_METHOD = "frappe.auth.get_logged_user"
PRINCIPAL_SETTINGS_DOCTYPE = "Principal Settings"
PRINCIPAL_SETTINGS_PATH = "/api/resource/{0}/{0}".format(quote(PRINCIPAL_SETTINGS_DOCTYPE, safe=""))
RETRY_ATTEMPTS = 3
RETRYABLE_HTTP = {502, 503, 504}
ALLOWED_PATHS = {
	f"/api/method/{LOGIN_METHOD}",
	f"/api/method/{EXPORT_METHOD}",
	f"/api/method/{DIAGNOSTICS_METHOD}",
	f"/api/method/{INBOUND_METHOD}",
	PRINCIPAL_SETTINGS_PATH,
}
MAX_IDENTITY_LENGTH = 140


def require_https_url(autods_url):
	text = clean(autods_url)
	try:
		parsed = urlparse(text)
		_port = parsed.port
	except ValueError as exc:
		raise PrincipalError("AutoDS URL must be an HTTPS site address.", "destination") from exc
	del _port
	if parsed.scheme != "https" or not parsed.netloc or parsed.path not in ("", "/"):
		raise PrincipalError("AutoDS URL must be an HTTPS site address.", "destination")
	if parsed.query or parsed.fragment or parsed.username or parsed.password:
		raise PrincipalError("AutoDS URL must be an HTTPS site address.", "destination")
	host, port = parse_https_endpoint(text if "://" in text else f"https://{text}")
	if port == 443:
		return f"https://{host}"
	return f"https://{host}:{port}"


def parse_row_list(value, label):
	if value in (None, ""):
		return []
	if isinstance(value, str):
		try:
			value = json.loads(value)
		except json.JSONDecodeError as exc:
			raise PrincipalError(label + " must be a list or a JSON list.", "json") from exc
		except (RecursionError, ValueError) as exc:
			raise PrincipalError(label + " must be a list or a JSON list.", "json") from exc
	if not isinstance(value, list):
		raise PrincipalError(label + " must be a list or a JSON list.", "json")
	return value


def remote_message(data):
	if isinstance(data, dict) and "message" in data:
		return data.get("message")
	return data


def retry_delay(attempt):
	return 0.2 * (attempt + 1)


def _assert_sync_path(path):
	text = clean(path)
	if text not in ALLOWED_PATHS:
		raise PrincipalError("The connector uses fixed API paths only.", "configuration")
	return text


def _bound_credentials(connection):
	url = require_https_url(connection.get("autods_url"))
	destination = clean(connection.get("credential_destination"))
	if not credentials_bound_to(url, destination):
		raise PrincipalError("Stored credentials are not authorized for this endpoint.", "authorization")
	key = connection.get("api_key") or ""
	secret = connection.get("api_secret") or ""
	if not key or not secret:
		raise PrincipalError("API Key and API Secret are required.", "auth")
	return url, key, secret


def remote_request(
	connection, method, path, payload=None, opener=None, sleeper=None, transport=None, classify_http=False
):
	url, key, secret = _bound_credentials(connection)
	path = _assert_sync_path(path)
	body = None if payload is None else json.dumps(payload).encode("utf-8")
	secrets = (key, secret)
	pause = sleeper or time.sleep
	deadline = connection.get("deadline") or new_deadline(ABSOLUTE_DEADLINE)
	client = transport or connection.get("transport") or HardenedHTTPSTransport(
		allow_private=bool(connection.get("allow_private")),
		resolver=connection.get("resolver"),
	)
	last_error = None
	headers = {
		"Authorization": f"token {key}:{secret}",
		"Accept": "application/json",
	}
	if body is not None:
		headers["Content-Type"] = "application/json"
	for attempt in range(RETRY_ATTEMPTS):
		remaining_timeout(deadline, ABSOLUTE_DEADLINE)
		try:
			if opener is not None:
				status, raw = _legacy_opener_request(opener, url, method, path, headers, body, deadline)
			else:
				status, _response_headers, raw = client.request(
					method, url, path, headers=headers, body=body, deadline=deadline
				)
			if status in RETRYABLE_HTTP and attempt < RETRY_ATTEMPTS - 1:
				_pause_within_deadline(pause, retry_delay(attempt), deadline)
				continue
			if status != 200:
				if classify_http:
					raise classified_http_error(status)
				raise PrincipalError("The AutoDS site returned an unexpected status.", "status")
			try:
				return parse_json_body(raw)
			except PrincipalError:
				raise
			except Exception:
				raise PrincipalError("The AutoDS response was not JSON.", "json") from None
		except PrincipalError as exc:
			last_error = PrincipalError(redact_secrets(str(exc), secrets), getattr(exc, "category", "configuration"))
			if getattr(exc, "category", "") in {"timeout", "destination"} and attempt < RETRY_ATTEMPTS - 1:
				_pause_within_deadline(pause, retry_delay(attempt), deadline)
				continue
			raise last_error from None
		except Exception:
			last_error = PrincipalError("The AutoDS site could not be reached.", "destination")
			if attempt < RETRY_ATTEMPTS - 1:
				_pause_within_deadline(pause, retry_delay(attempt), deadline)
				continue
			raise last_error from None
	raise last_error or PrincipalError("The AutoDS site could not be reached.", "destination")


def _pause_within_deadline(pause, delay, deadline):
	left = remaining_timeout(deadline, delay)
	pause(min(delay, left))
	remaining_timeout(deadline, ABSOLUTE_DEADLINE)


def _legacy_opener_request(opener, url, method, path, headers, body, deadline):
	"""Keep injected openers working for unit tests that stub urllib."""
	from urllib.error import HTTPError, URLError
	from urllib.request import Request

	request = Request(url + path, data=body, method=method)
	for key, value in headers.items():
		request.add_header(key, value)
	timeout = remaining_timeout(deadline, 30)
	try:
		with opener.open(request, timeout=timeout) as response:
			raw = response.read()
			status = getattr(response, "status", 200)
			return status, raw
	except HTTPError as exc:
		detail = exc.read() if exc.fp else b""
		if exc.code in RETRYABLE_HTTP:
			return exc.code, detail
		raise PrincipalError("The AutoDS site returned an unexpected status.", "status") from None
	except TimeoutError as exc:
		raise PrincipalError("The AutoDS request exceeded the time limit.", "timeout") from exc
	except (URLError, OSError) as exc:
		raise PrincipalError("The AutoDS site could not be reached.", "destination") from exc


def logged_user(connection, opener=None, transport=None, classify_http=False):
	data = remote_request(
		connection,
		"GET",
		f"/api/method/{LOGIN_METHOD}",
		opener=opener,
		transport=transport,
		classify_http=classify_http,
	)
	if not isinstance(data, dict) or "message" not in data:
		raise PrincipalError("AutoDS login failed.", "auth")
	user = data.get("message")
	if not isinstance(user, str) or not clean(user) or clean(user).lower() == "guest":
		raise PrincipalError("AutoDS login failed.", "auth")
	return clean(user)


def classified_http_error(status):
	if status == 401:
		return PrincipalError(
			"AutoDS authentication failed. The API credentials may be invalid or expired.",
			"auth",
		)
	if status == 403:
		return PrincipalError(
			"The remote user is not permitted to read Principal Settings.",
			"authorization",
		)
	if status == 404:
		return PrincipalError("Principal Settings was not found on the AutoDS site.", "configuration")
	if status in {417, 500}:
		return PrincipalError("The AutoDS site returned an application error.", "status")
	return PrincipalError("The AutoDS site returned an unexpected status.", "status")


def _untrusted_identity(value):
	if value is None:
		return ""
	if isinstance(value, bool) or not isinstance(value, (str, int)):
		raise PrincipalError("The remote Principal Settings response was not valid.", "json")
	text = clean(value)
	if len(text) > MAX_IDENTITY_LENGTH:
		raise PrincipalError("The remote Principal Settings response was not valid.", "json")
	return text


def _normalized_site(value):
	text = clean(value)
	if not text:
		return ""
	try:
		return normalize_site_host(text)
	except PrincipalError:
		return text


def fetch_principal_settings(connection, opener=None, transport=None):
	"""Read remote Principal Settings and return only site_identifier and dealer_code."""
	data = remote_request(
		connection,
		"GET",
		PRINCIPAL_SETTINGS_PATH,
		opener=opener,
		transport=transport,
		classify_http=True,
	)
	if not isinstance(data, dict):
		raise PrincipalError("The remote Principal Settings response was not valid.", "json")
	exc_type = data.get("exc_type")
	if isinstance(exc_type, str) and clean(exc_type) == "PermissionError":
		raise PrincipalError(
			"The remote user is not permitted to read Principal Settings.",
			"authorization",
		)
	if isinstance(exc_type, str) and clean(exc_type):
		raise PrincipalError("The AutoDS site returned an application error.", "status")
	payload = data.get("data")
	if not isinstance(payload, dict):
		raise PrincipalError("The remote Principal Settings response was not valid.", "json")
	site_identifier = _untrusted_identity(payload.get("site_identifier"))
	dealer_code = _untrusted_identity(payload.get("dealer_code"))
	payload.clear()
	data.clear()
	return {"site_identifier": site_identifier, "dealer_code": dealer_code}


def _check(status, **extra):
	row = {"status": status}
	row.update(extra)
	return row


def _finding(code, message, recommendation):
	return {"code": code, "message": message, "recommendation": recommendation}


def diagnose_remote_identity(
	connection,
	*,
	expected_site,
	expected_dealer_code,
	enabled=True,
	opener=None,
	transport=None,
):
	"""Compare remote Principal Settings identity with the linked Network Dealer.

	This helper is read-only. It does not save documents or pull export data.
	"""
	secrets = (connection.get("api_key") or "", connection.get("api_secret") or "")
	findings = []
	recommendations = []
	remote_url = clean(connection.get("autods_url"))
	checks = {
		"authentication": _check("skipped"),
		"principal_settings_read": _check("skipped"),
		"site_identifier": {"expected": clean(expected_site), "actual": "", "match": False},
		"dealer_code": {"expected": clean(expected_dealer_code), "actual": "", "match": False},
	}

	def add(code, message, recommendation):
		findings.append(_finding(code, message, recommendation))
		if recommendation not in recommendations:
			recommendations.append(recommendation)

	def finish(status):
		result = {
			"status": status,
			"remote_url": remote_url,
			"checks": checks,
			"findings": findings,
			"recommendations": recommendations,
		}
		return sanitize_payload(result, secrets)

	if not enabled:
		add(
			"disabled_connection",
			"The Dealer Connection is not enabled.",
			"Enable the Dealer Connection, then run Diagnose Remote Settings again.",
		)
		return finish("failed")
	try:
		remote_url = require_https_url(connection.get("autods_url"))
	except PrincipalError as exc:
		add(
			"invalid_url",
			redact_secrets(str(exc), secrets),
			"Set AutoDS URL to an HTTPS site address with no path, query, or credentials.",
		)
		return finish("failed")
	if not secrets[0] or not secrets[1]:
		add(
			"missing_credentials",
			"API Key and API Secret are required.",
			"Enter both API credentials on the Dealer Connection and save.",
		)
		return finish("failed")
	if not credentials_bound_to(remote_url, connection.get("credential_destination")):
		add(
			"unbound_credentials",
			"Stored credentials are not authorized for this endpoint.",
			"Re-enter both API credentials for the current AutoDS URL, then save.",
		)
		return finish("failed")

	bound = dict(connection)
	bound["autods_url"] = remote_url
	try:
		logged_user(bound, opener=opener, transport=transport)
		checks["authentication"] = _check("passed")
	except PrincipalError as exc:
		message = redact_secrets(str(exc), secrets)
		checks["authentication"] = _check("failed")
		category = getattr(exc, "category", "")
		if (
			category in {"auth", "status"}
			or "authentication" in message.lower()
			or "login failed" in message.lower()
			or "unexpected status" in message.lower()
		):
			add(
				"authentication_failure",
				message or "AutoDS authentication failed.",
				"Confirm the AutoDS API Key and API Secret, then save the Dealer Connection.",
			)
			add(
				"invalid_credentials",
				"The remote site rejected the stored API credentials.",
				"Generate a current API key and secret for the AutoDS API user and save both values.",
			)
		elif category == "timeout":
			add(
				"network_timeout",
				message,
				"Retry after the dealer site responds. Confirm HTTPS reachability and the request deadline.",
			)
		elif category == "redirect":
			add(
				"https_failure",
				message,
				"Use the dealer HTTPS site address that does not redirect to another host.",
			)
		else:
			add(
				"https_failure",
				message,
				"Confirm the AutoDS URL, TLS certificate, and network path to the dealer site.",
			)
		return finish("failed")

	try:
		remote = fetch_principal_settings(bound, opener=opener, transport=transport)
		checks["principal_settings_read"] = _check("passed")
	except PrincipalError as exc:
		message = redact_secrets(str(exc), secrets)
		checks["principal_settings_read"] = _check("failed")
		category = getattr(exc, "category", "")
		lowered = message.lower()
		if category == "authorization" or "not permitted" in lowered:
			add(
				"permission_denied",
				message,
				"Grant the AutoDS API user read access to Principal Settings. Do not grant extra roles from this diagnostic.",
			)
		elif "not found" in lowered:
			add(
				"doctype_not_found",
				message,
				"Install AutoDS on the dealer site and confirm the Principal Settings DocType exists.",
			)
		elif category == "json":
			add(
				"invalid_response",
				message,
				"Confirm the dealer site returns a Principal Settings document over the Frappe REST API.",
			)
		elif category == "timeout":
			add(
				"network_timeout",
				message,
				"Retry after the dealer site responds. Confirm HTTPS reachability and the request deadline.",
			)
		elif category == "auth":
			add(
				"authentication_failure",
				message,
				"Confirm the AutoDS API Key and API Secret, then save the Dealer Connection.",
			)
		elif "application error" in lowered:
			add(
				"remote_exception",
				message,
				"Inspect AutoDS Principal Settings and the dealer error log. This diagnostic does not change remote configuration.",
			)
		else:
			add(
				"https_failure",
				message,
				"Confirm the AutoDS URL, TLS certificate, and network path to the dealer site.",
			)
		return finish("failed")

	actual_site = remote.get("site_identifier") or ""
	actual_code = remote.get("dealer_code") or ""
	expected_site_norm = _normalized_site(expected_site)
	actual_site_norm = _normalized_site(actual_site)
	expected_code_norm = clean(expected_dealer_code)
	actual_code_norm = clean(actual_code)
	site_match = bool(expected_site_norm) and expected_site_norm == actual_site_norm
	code_match = bool(expected_code_norm) and expected_code_norm == actual_code_norm
	checks["site_identifier"] = {
		"expected": clean(expected_site),
		"actual": actual_site,
		"match": site_match,
	}
	checks["dealer_code"] = {
		"expected": clean(expected_dealer_code),
		"actual": actual_code,
		"match": code_match,
	}
	if not actual_site:
		add(
			"missing_site_identifier",
			"Remote Principal Settings has no Site Identifier.",
			"Set Site Identifier on the dealer Principal Settings to this Network Dealer hostname.",
		)
	elif not site_match:
		add(
			"site_identifier_mismatch",
			"Remote Site Identifier does not match this Network Dealer.",
			"Align Principal Settings Site Identifier with Network Dealer Site Identifier.",
		)
	if not actual_code:
		add(
			"missing_dealer_code",
			"Remote Principal Settings has no Dealer Code.",
			"Set Dealer Code on the dealer Principal Settings to this Network Dealer code.",
		)
	elif not code_match:
		add(
			"dealer_code_mismatch",
			"Remote Dealer Code does not match this Network Dealer.",
			"Align Principal Settings Dealer Code with Network Dealer Dealer Code.",
		)
	if findings:
		return finish("mismatch")
	return finish("success")


def fetch_export(connection, opener=None, transport=None, classify_http=False):
	data = remote_request(
		connection,
		"GET",
		f"/api/method/{EXPORT_METHOD}",
		opener=opener,
		transport=transport,
		classify_http=classify_http,
	)
	payload = remote_message(data)
	if not isinstance(payload, dict):
		raise PrincipalError("The AutoDS export must be a JSON object.", "json")
	return payload


def fetch_export_diagnostics(connection, opener=None, transport=None, classify_http=False):
	"""Read the AutoDS export diagnostics endpoint. Counts come from the remote payload."""
	data = remote_request(
		connection,
		"GET",
		f"/api/method/{DIAGNOSTICS_METHOD}",
		opener=opener,
		transport=transport,
		classify_http=classify_http,
	)
	payload = remote_message(data)
	if not isinstance(payload, dict):
		raise PrincipalError("The AutoDS export diagnostics must be a JSON object.", "json")
	return payload


def post_inbound(connection, payload, opener=None, transport=None):
	data = remote_request(
		connection,
		"POST",
		f"/api/method/{INBOUND_METHOD}",
		payload,
		opener=opener,
		transport=transport,
	)
	return remote_message(data)
