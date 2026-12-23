# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""HTTPS calls to a dealer AutoDS site. This module does not import Frappe."""

from __future__ import annotations

import json
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from autods_principal.rules import PrincipalError, clean

SECRET_MARK = "[redacted]"
EXPORT_METHOD = "autods.principal_management.principal_export.get_export"
INBOUND_METHOD = "autods.principal_management.principal_inbound.receive"
LOGIN_METHOD = "frappe.auth.get_logged_user"
RETRY_ATTEMPTS = 3
RETRYABLE_HTTP = {502, 503, 504}


class _NoRedirect(HTTPRedirectHandler):
	def redirect_request(self, req, fp, code, msg, headers, newurl):
		raise PrincipalError("AutoDS URL redirected to another address.")


def require_https_url(autods_url):
	text = clean(autods_url)
	parsed = urlparse(text)
	if parsed.scheme != "https" or not parsed.netloc or parsed.path not in ("", "/"):
		raise PrincipalError("AutoDS URL must be an HTTPS site address.")
	if parsed.query or parsed.fragment or parsed.username or parsed.password:
		raise PrincipalError("AutoDS URL must be an HTTPS site address.")
	return f"https://{parsed.netloc}"


def redact_secrets(text, secrets):
	message = str(text or "")
	for secret in secrets or ():
		token = str(secret or "")
		if token:
			message = message.replace(token, SECRET_MARK)
	return message


def parse_row_list(value, label):
	if value in (None, ""):
		return []
	if isinstance(value, str):
		try:
			value = json.loads(value)
		except json.JSONDecodeError as exc:
			raise PrincipalError(label + " must be a list or a JSON list.") from exc
	if not isinstance(value, list):
		raise PrincipalError(label + " must be a list or a JSON list.")
	return value


def remote_message(data):
	if isinstance(data, dict) and "message" in data:
		return data.get("message")
	return data


def retry_delay(attempt):
	return 0.2 * (attempt + 1)


def remote_request(connection, method, path, payload=None, opener=None, sleeper=None):
	base = require_https_url(connection.get("autods_url"))
	url = base + path
	body = None if payload is None else json.dumps(payload).encode("utf-8")
	token = f"{connection.get('api_key') or ''}:{connection.get('api_secret') or ''}"
	client = opener or build_opener(_NoRedirect)
	secrets = (connection.get("api_key"), connection.get("api_secret"))
	pause = sleeper or time.sleep
	last_error = None
	for attempt in range(RETRY_ATTEMPTS):
		request = Request(url, data=body, method=method)
		request.add_header("Authorization", f"token {token}")
		request.add_header("Accept", "application/json")
		if body is not None:
			request.add_header("Content-Type", "application/json")
		try:
			with client.open(request, timeout=30) as response:
				raw = response.read().decode("utf-8") or "{}"
				return json.loads(raw)
		except PrincipalError:
			raise
		except HTTPError as exc:
			detail = exc.read().decode("utf-8", errors="replace") if exc.fp else str(exc)
			last_error = PrincipalError(redact_secrets(detail or str(exc), secrets))
			if exc.code in RETRYABLE_HTTP and attempt < RETRY_ATTEMPTS - 1:
				pause(retry_delay(attempt))
				continue
			raise last_error from None
		except json.JSONDecodeError as exc:
			raise PrincipalError(redact_secrets(str(exc), secrets)) from None
		except (URLError, TimeoutError, OSError) as exc:
			last_error = PrincipalError(redact_secrets(str(exc), secrets))
			if attempt < RETRY_ATTEMPTS - 1:
				pause(retry_delay(attempt))
				continue
			raise last_error from None
	raise last_error or PrincipalError("The AutoDS site could not be reached.")


def logged_user(connection, opener=None):
	data = remote_request(connection, "GET", f"/api/method/{LOGIN_METHOD}", opener=opener)
	return clean(remote_message(data))


def fetch_export(connection, opener=None):
	data = remote_request(connection, "GET", f"/api/method/{EXPORT_METHOD}", opener=opener)
	payload = remote_message(data)
	if not isinstance(payload, dict):
		raise PrincipalError("The AutoDS export must be a JSON object.")
	return payload


def post_inbound(connection, payload, opener=None):
	data = remote_request(
		connection,
		"POST",
		f"/api/method/{INBOUND_METHOD}",
		payload,
		opener=opener,
	)
	return remote_message(data)
