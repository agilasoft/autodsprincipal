# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""HTTPS calls to a dealer AutoDS site. This module does not import Frappe."""

from __future__ import annotations

import json
import time
from urllib.parse import urlparse

from autods_principal.integrations.https_transport import (
	ABSOLUTE_DEADLINE,
	HardenedHTTPSTransport,
	new_deadline,
	parse_https_endpoint,
	parse_json_body,
	redact_secrets,
	remaining_timeout,
)
from autods_principal.rules import PrincipalError, clean, credentials_bound_to

EXPORT_METHOD = "autods.principal_management.principal_export.get_export"
INBOUND_METHOD = "autods.principal_management.principal_inbound.receive"
LOGIN_METHOD = "frappe.auth.get_logged_user"
RETRY_ATTEMPTS = 3
RETRYABLE_HTTP = {502, 503, 504}
ALLOWED_PATHS = {
	f"/api/method/{LOGIN_METHOD}",
	f"/api/method/{EXPORT_METHOD}",
	f"/api/method/{INBOUND_METHOD}",
}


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


def remote_request(connection, method, path, payload=None, opener=None, sleeper=None, transport=None):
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


def logged_user(connection, opener=None, transport=None):
	data = remote_request(
		connection,
		"GET",
		f"/api/method/{LOGIN_METHOD}",
		opener=opener,
		transport=transport,
	)
	if not isinstance(data, dict) or "message" not in data:
		raise PrincipalError("AutoDS login failed.", "auth")
	user = data.get("message")
	if not isinstance(user, str) or not clean(user) or clean(user).lower() == "guest":
		raise PrincipalError("AutoDS login failed.", "auth")
	return clean(user)


def fetch_export(connection, opener=None, transport=None):
	data = remote_request(
		connection,
		"GET",
		f"/api/method/{EXPORT_METHOD}",
		opener=opener,
		transport=transport,
	)
	payload = remote_message(data)
	if not isinstance(payload, dict):
		raise PrincipalError("The AutoDS export must be a JSON object.", "json")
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
