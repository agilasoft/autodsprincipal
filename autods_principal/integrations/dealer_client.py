# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Server-side HTTPS client for a Network Dealer AutoDS site.

This module does not sync records, schedule jobs, or create remote users.
"""

from __future__ import annotations

import ipaddress
import json
import socket
import ssl
from urllib.parse import quote

from autods_principal.rules import PrincipalError, clean, derive_api_base_url, normalize_site_host

SECRET_MARK = "[redacted]"
PING_PATH = "/api/method/ping"
LOGGED_USER_PATH = "/api/method/frappe.auth.get_logged_user"
COMPANY_PATH = "/api/resource/Company/"
ALLOWED_PREFIXES = (PING_PATH, LOGGED_USER_PATH, COMPANY_PATH)
CONNECT_TIMEOUT = 10
READ_TIMEOUT = 20
MAX_RESPONSE_BYTES = 1_000_000
METADATA_HOSTS = {
	"metadata.google.internal",
	"metadata.goog",
	"instance-data",
}


def redact_secrets(text, secrets):
	message = str(text or "")
	for secret in secrets or ():
		token = str(secret or "")
		if token:
			message = message.replace(token, SECRET_MARK)
	return message


def sanitize_payload(value, secrets):
	if isinstance(value, dict):
		cleaned = {}
		for key, item in value.items():
			name = str(key).lower()
			if name in {"api_key", "api_secret", "authorization", "password", "secret", "token"}:
				cleaned[key] = SECRET_MARK
			else:
				cleaned[key] = sanitize_payload(item, secrets)
		return cleaned
	if isinstance(value, list):
		return [sanitize_payload(item, secrets) for item in value]
	if isinstance(value, str):
		return redact_secrets(value, secrets)
	return value


def is_blocked_ip(address):
	ip = ipaddress.ip_address(address)
	if (
		ip.is_private
		or ip.is_loopback
		or ip.is_link_local
		or ip.is_multicast
		or ip.is_reserved
		or ip.is_unspecified
		or not ip.is_global
	):
		return True
	if ip.version == 4 and ip in ipaddress.ip_network("169.254.0.0/16"):
		return True
	if ip.version == 4 and ip in ipaddress.ip_network("100.64.0.0/10"):
		return True
	return False


def resolve_public_addresses(hostname, resolver=None):
	host = normalize_site_host(hostname)
	if host in METADATA_HOSTS or host.endswith(".internal"):
		raise PrincipalError("The dealer hostname is not a public destination.")
	lookup = resolver or socket.getaddrinfo
	try:
		records = lookup(host, 443, type=socket.SOCK_STREAM)
	except OSError as exc:
		raise PrincipalError("The dealer hostname could not be resolved.") from exc
	addresses = []
	for record in records:
		sockaddr = record[4]
		address = sockaddr[0]
		if is_blocked_ip(address):
			raise PrincipalError("The dealer hostname resolves to a non-public address.")
		if address not in addresses:
			addresses.append(address)
	if not addresses:
		raise PrincipalError("The dealer hostname could not be resolved.")
	return addresses


def _assert_fixed_path(path):
	text = clean(path)
	if not text.startswith("/"):
		raise PrincipalError("The connector uses fixed API paths only.")
	if text in (PING_PATH, LOGGED_USER_PATH):
		return text
	if text.startswith(COMPANY_PATH) and text != COMPANY_PATH:
		name = text[len(COMPANY_PATH) :]
		if not name or "/" in name or "?" in name or "#" in name:
			raise PrincipalError("The connector uses fixed API paths only.")
		return text
	raise PrincipalError("The connector uses fixed API paths only.")


def company_resource_path(company):
	name = clean(company)
	if not name:
		raise PrincipalError("Remote company is required.")
	return COMPANY_PATH + quote(name, safe="")


class PinnedHTTPSConnection:
	"""HTTPS GET pinned to a resolved public address, with TLS verification."""

	def __init__(self, hostname, address, timeout=CONNECT_TIMEOUT):
		self.hostname = hostname
		self.address = address
		self.timeout = timeout

	def get(self, path, headers):
		path = _assert_fixed_path(path)
		context = ssl.create_default_context()
		raw = socket.create_connection((self.address, 443), timeout=self.timeout)
		try:
			peer = raw.getpeername()[0]
			if peer != self.address or is_blocked_ip(peer):
				raise PrincipalError("The connection destination is not the resolved public address.")
			tls = context.wrap_socket(raw, server_hostname=self.hostname)
		except Exception:
			raw.close()
			raise
		try:
			tls.settimeout(READ_TIMEOUT)
			header_lines = [f"GET {path} HTTP/1.1", f"Host: {self.hostname}", "Connection: close"]
			for key, value in headers.items():
				header_lines.append(f"{key}: {value}")
			payload = ("\r\n".join(header_lines) + "\r\n\r\n").encode("ascii")
			tls.sendall(payload)
			chunks = []
			total = 0
			while True:
				chunk = tls.recv(65536)
				if not chunk:
					break
				total += len(chunk)
				if total > MAX_RESPONSE_BYTES:
					raise PrincipalError("The dealer response exceeded the size limit.")
				chunks.append(chunk)
			raw_response = b"".join(chunks)
		finally:
			tls.close()
		return _parse_http_response(raw_response)


def _parse_http_response(raw_response):
	try:
		header_blob, body = raw_response.split(b"\r\n\r\n", 1)
	except ValueError as exc:
		raise PrincipalError("The dealer response was not valid HTTP.") from exc
	header_text = header_blob.decode("iso-8859-1", errors="replace")
	lines = header_text.split("\r\n")
	if not lines:
		raise PrincipalError("The dealer response was not valid HTTP.")
	parts = lines[0].split(" ", 2)
	if len(parts) < 2 or not parts[1].isdigit():
		raise PrincipalError("The dealer response was not valid HTTP.")
	status = int(parts[1])
	headers = {}
	for line in lines[1:]:
		if ":" not in line:
			continue
		key, value = line.split(":", 1)
		headers[key.strip().lower()] = value.strip()
	if headers.get("transfer-encoding", "").lower() == "chunked":
		body = _decode_chunked(body)
	if len(body) > MAX_RESPONSE_BYTES:
		raise PrincipalError("The dealer response exceeded the size limit.")
	return status, headers, body


def _decode_chunked(body):
	out = bytearray()
	rest = body
	while rest:
		line, _, rest = rest.partition(b"\r\n")
		try:
			size = int(line.split(b";", 1)[0], 16)
		except ValueError as exc:
			raise PrincipalError("The dealer response was not valid HTTP.") from exc
		if size == 0:
			break
		if len(out) + size > MAX_RESPONSE_BYTES:
			raise PrincipalError("The dealer response exceeded the size limit.")
		out.extend(rest[:size])
		rest = rest[size:]
		if rest.startswith(b"\r\n"):
			rest = rest[2:]
	return bytes(out)


def default_transport(hostname, path, headers, resolver=None):
	addresses = resolve_public_addresses(hostname, resolver=resolver)
	last_error = None
	for address in addresses:
		try:
			return PinnedHTTPSConnection(hostname, address).get(path, headers)
		except PrincipalError:
			raise
		except OSError as exc:
			last_error = exc
	raise PrincipalError("The dealer site could not be reached.") from last_error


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
	):
		self.site_identifier = normalize_site_host(site_identifier)
		self.api_base_url = derive_api_base_url(self.site_identifier)
		self.api_key = api_key or ""
		self.api_secret = api_secret or ""
		self.companies = list(companies or [])
		self.transport = transport
		self.resolver = resolver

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
		return cls(
			site_identifier=dealer.get("site_identifier"),
			api_key=key or "",
			api_secret=secret or "",
			companies=companies,
			transport=transport,
			resolver=resolver,
		)

	@property
	def secrets(self):
		return (self.api_key, self.api_secret)

	def ping(self):
		data = self._get(PING_PATH, authenticated=False)
		message = _message(data)
		if clean(message).lower() != "pong":
			raise PrincipalError("The dealer ping did not return pong.")
		return {"ok": 1, "check": "ping", "detail": "pong"}

	def get_logged_user(self):
		if not self.api_key or not self.api_secret:
			raise PrincipalError("API Key and API Secret are required.")
		data = self._get(LOGGED_USER_PATH, authenticated=True)
		user = clean(_message(data))
		if not user or user.lower() == "guest":
			raise PrincipalError("The dealer credentials did not authenticate a user.")
		return {"ok": 1, "check": "auth", "user": user}

	def verify_company(self, company, map_site_identifier=""):
		name = clean(company)
		if not name:
			raise PrincipalError("Remote company is required.")
		map_site = clean(map_site_identifier)
		if map_site and normalize_site_host(map_site) != self.site_identifier:
			raise PrincipalError("A company map site identifier must match the dealer endpoint.")
		if not self.api_key or not self.api_secret:
			raise PrincipalError("API Key and API Secret are required.")
		data = self._get(company_resource_path(name), authenticated=True)
		payload = data.get("data") if isinstance(data, dict) else None
		remote_name = ""
		if isinstance(payload, dict):
			remote_name = clean(payload.get("name"))
		if remote_name != name:
			raise PrincipalError("The remote company was not found on the dealer site.")
		return {"ok": 1, "check": "company", "company": name}

	def test_connection(self):
		result = {
			"ok": 0,
			"status": "Failed",
			"checks": {"ping": None, "auth": None, "companies": []},
			"error": "",
		}
		try:
			result["checks"]["ping"] = self.ping()
			result["checks"]["auth"] = self.get_logged_user()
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
			result["error"] = redact_secrets(str(exc), self.secrets)
		return sanitize_payload(result, self.secrets)

	def _get(self, path, authenticated):
		path = _assert_fixed_path(path)
		headers = {"Accept": "application/json"}
		if authenticated:
			headers["Authorization"] = f"token {self.api_key}:{self.api_secret}"
		try:
			if self.transport:
				status, response_headers, body = self.transport(self.site_identifier, path, headers)
			else:
				status, response_headers, body = default_transport(
					self.site_identifier, path, headers, resolver=self.resolver
				)
		except PrincipalError:
			raise
		except Exception as exc:
			raise PrincipalError(redact_secrets(str(exc), self.secrets)) from None
		if status in range(300, 400) or (response_headers or {}).get("location"):
			raise PrincipalError("The dealer site redirected to another address.")
		if status >= 400:
			detail = (
				body.decode("utf-8", errors="replace") if isinstance(body, (bytes, bytearray)) else str(body)
			)
			raise PrincipalError(redact_secrets(detail or f"HTTP {status}", self.secrets))
		raw = body.decode("utf-8") if isinstance(body, (bytes, bytearray)) else str(body or "")
		if len(raw.encode("utf-8")) > MAX_RESPONSE_BYTES:
			raise PrincipalError("The dealer response exceeded the size limit.")
		try:
			data = json.loads(raw or "{}")
		except json.JSONDecodeError as exc:
			raise PrincipalError("The dealer response was not JSON.") from exc
		return sanitize_payload(data, self.secrets)


def _message(data):
	if isinstance(data, dict) and "message" in data:
		return data.get("message")
	return data
