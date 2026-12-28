# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Pinned HTTPS transport for dealer connection tests and AutoDS sync.

This module does not import Frappe. Production callers never allow private
destinations. Tests may pass allow_private only for a local stub.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import socket
import ssl
import threading
import time
from urllib.parse import urlparse

from autods_principal.rules import PrincipalError, clean, normalize_site_host

SECRET_MARK = "[redacted]"
CONNECT_TIMEOUT = 10
READ_TIMEOUT = 20
ABSOLUTE_DEADLINE = 30
MAX_RESPONSE_BYTES = 1_000_000
MAX_JSON_DEPTH = 32
MAX_JSON_NODES = 20_000
MAX_JSON_STRING = 100_000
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
	"""Redact credential fields and secret values in diagnostics and test results."""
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


def parse_https_endpoint(url):
	"""Return hostname and port from an HTTPS site address with no path."""
	text = clean(url)
	if not text or any(mark in text for mark in (" ", "\r", "\n", "\x00", "\\")):
		raise PrincipalError("The dealer endpoint must be an HTTPS site address.", "destination")
	try:
		parsed = urlparse(text)
		port = parsed.port
	except ValueError as exc:
		raise PrincipalError("The dealer endpoint must be an HTTPS site address.", "destination") from exc
	if parsed.scheme != "https" or not parsed.hostname:
		raise PrincipalError("The dealer endpoint must be an HTTPS site address.", "destination")
	if parsed.path not in ("", "/") or parsed.query or parsed.fragment or parsed.username or parsed.password:
		raise PrincipalError("The dealer endpoint must be an HTTPS site address.", "destination")
	host = parsed.hostname.rstrip(".").lower()
	try:
		ipaddress.ip_address(host)
	except ValueError:
		pass
	else:
		raise PrincipalError("The dealer endpoint must be a hostname, not an IP address.", "destination")
	try:
		host = normalize_site_host(host)
	except PrincipalError as exc:
		raise PrincipalError("The dealer endpoint must be an HTTPS site address.", "destination") from exc
	if port is None:
		port = 443
	if port < 1 or port > 65535:
		raise PrincipalError("The dealer endpoint must be an HTTPS site address.", "destination")
	return host, port


def remaining_timeout(deadline, fallback):
	left = deadline - time.monotonic()
	if left <= 0:
		raise PrincipalError("The dealer request exceeded the time limit.", "timeout")
	return min(fallback, left)


def new_deadline(seconds=ABSOLUTE_DEADLINE):
	return time.monotonic() + float(seconds)


def resolve_public_addresses(hostname, port=443, resolver=None, allow_private=False, deadline=None):
	host = normalize_site_host(hostname)
	if host in METADATA_HOSTS or host.endswith(".internal"):
		raise PrincipalError("The dealer hostname is not a public destination.", "destination")
	lookup = resolver or socket.getaddrinfo
	timeout = CONNECT_TIMEOUT
	if deadline is not None:
		timeout = remaining_timeout(deadline, CONNECT_TIMEOUT)
	records = _lookup_with_timeout(lookup, host, port, timeout)
	addresses = []
	for record in records:
		sockaddr = record[4]
		address = sockaddr[0]
		if not allow_private and is_blocked_ip(address):
			raise PrincipalError("The dealer hostname resolves to a non-public address.", "destination")
		if address not in addresses:
			addresses.append(address)
	if not addresses:
		raise PrincipalError("The dealer hostname could not be resolved.", "dns")
	return addresses


def _lookup_with_timeout(lookup, host, port, timeout):
	result = {}

	def run():
		try:
			result["records"] = lookup(host, port, type=socket.SOCK_STREAM)
		except Exception as exc:
			result["error"] = exc

	thread = threading.Thread(target=run, daemon=True)
	thread.start()
	thread.join(timeout)
	if thread.is_alive():
		raise PrincipalError("The dealer request exceeded the time limit.", "timeout")
	if "error" in result:
		error = result["error"]
		if isinstance(error, PrincipalError):
			raise error
		raise PrincipalError("The dealer hostname could not be resolved.", "dns") from error
	return result.get("records") or []


def validate_auth_header(value):
	text = str(value or "")
	if "\r" in text or "\n" in text or "\x00" in text:
		raise PrincipalError("The authorization header is not valid.", "authorization")
	if not text.startswith("token "):
		raise PrincipalError("The authorization header is not valid.", "authorization")
	token = text[6:]
	if ":" not in token:
		raise PrincipalError("The authorization header is not valid.", "authorization")
	key, secret = token.split(":", 1)
	if not key or not secret:
		raise PrincipalError("The authorization header is not valid.", "authorization")
	return text


def validate_request_headers(headers):
	cleaned = {}
	for key, value in (headers or {}).items():
		name = str(key)
		text = str(value)
		if not name or "\r" in name or "\n" in name or ":" in name:
			raise PrincipalError("A request header is not valid.", "configuration")
		if "\r" in text or "\n" in text or "\x00" in text:
			raise PrincipalError("A request header is not valid.", "configuration")
		if name.lower() == "authorization":
			text = validate_auth_header(text)
		cleaned[name] = text
	return cleaned


def json_resource_limits(value):
	stack = [(value, 1)]
	nodes = 0
	while stack:
		item, depth = stack.pop()
		nodes += 1
		if nodes > MAX_JSON_NODES:
			raise PrincipalError("The dealer response JSON exceeded the resource limit.", "json")
		if depth > MAX_JSON_DEPTH:
			raise PrincipalError("The dealer response JSON was too deeply nested.", "json")
		if isinstance(item, str) and len(item) > MAX_JSON_STRING:
			raise PrincipalError("The dealer response JSON exceeded the resource limit.", "json")
		if isinstance(item, dict):
			for key, nested in item.items():
				if not isinstance(key, str):
					raise PrincipalError("The dealer response JSON used an unexpected structure.", "json")
				stack.append((nested, depth + 1))
		elif isinstance(item, list):
			for nested in item:
				stack.append((nested, depth + 1))
		elif item is not None and not isinstance(item, (str, int, float, bool)):
			raise PrincipalError("The dealer response JSON used an unexpected structure.", "json")


def parse_json_body(raw, secrets=()):
	"""Parse a JSON body. Business values are left unchanged.

	`secrets` is accepted so callers can keep a stable signature. Diagnostics
	redact secrets separately. Export payloads are not rewritten because a
	field happens to contain a credential substring.
	"""
	del secrets
	if raw is None:
		raw = b""
	if isinstance(raw, str):
		try:
			raw = raw.encode("utf-8")
		except UnicodeEncodeError as exc:
			raise PrincipalError("The dealer response was not valid UTF-8.", "encoding") from exc
	if len(raw) > MAX_RESPONSE_BYTES:
		raise PrincipalError("The dealer response exceeded the size limit.", "oversized")
	try:
		text = raw.decode("utf-8")
	except UnicodeDecodeError as exc:
		raise PrincipalError("The dealer response was not valid UTF-8.", "encoding") from exc
	try:
		data = json.loads(text or "null")
	except json.JSONDecodeError as exc:
		raise PrincipalError("The dealer response was not JSON.", "json") from exc
	except (RecursionError, ValueError, OverflowError) as exc:
		raise PrincipalError("The dealer response JSON exceeded the resource limit.", "json") from exc
	try:
		json_resource_limits(data)
	except PrincipalError:
		raise
	except RecursionError as exc:
		raise PrincipalError("The dealer response JSON was too deeply nested.", "json") from exc
	return data


class HardenedHTTPSTransport:
	"""HTTPS request pinned to a resolved address, with TLS verification."""

	def __init__(
		self,
		*,
		resolver=None,
		allow_private=False,
		connect_timeout=CONNECT_TIMEOUT,
		read_timeout=READ_TIMEOUT,
		deadline_seconds=ABSOLUTE_DEADLINE,
		ssl_context=None,
		connector=None,
		peer_name=None,
	):
		self.resolver = resolver
		self.allow_private = allow_private
		self.connect_timeout = connect_timeout
		self.read_timeout = read_timeout
		self.deadline_seconds = deadline_seconds
		self.ssl_context = ssl_context
		self.connector = connector or socket.create_connection
		self.peer_name = peer_name

	def request(self, method, url, path, headers=None, body=None, deadline=None):
		host, port = parse_https_endpoint(url)
		return self.request_host(method, host, port, path, headers=headers, body=body, deadline=deadline)

	def request_host(self, method, hostname, port, path, headers=None, body=None, deadline=None):
		method = clean(method).upper()
		if method not in {"GET", "POST"}:
			raise PrincipalError("The connector uses GET and POST only.", "configuration")
		path = _assert_absolute_path(path)
		headers = validate_request_headers(headers)
		if deadline is None:
			deadline = new_deadline(self.deadline_seconds)
		remaining_timeout(deadline, self.deadline_seconds)
		addresses = resolve_public_addresses(
			hostname,
			port=port,
			resolver=self.resolver,
			allow_private=self.allow_private,
			deadline=deadline,
		)
		last_error = None
		for address in addresses:
			remaining_timeout(deadline, self.deadline_seconds)
			try:
				return self._one_request(method, hostname, port, path, headers, body, address, deadline)
			except PrincipalError:
				raise
			except TimeoutError as exc:
				last_error = PrincipalError("The dealer request exceeded the time limit.", "timeout")
				last_error.__cause__ = exc
			except ssl.SSLError as exc:
				raise PrincipalError("The dealer TLS certificate could not be verified.", "tls") from exc
			except OSError as exc:
				last_error = PrincipalError("The dealer site could not be reached.", "destination")
				last_error.__cause__ = exc
			except Exception as exc:
				raise PrincipalError("The dealer response was not valid HTTP.", "framing") from exc
		raise last_error or PrincipalError("The dealer site could not be reached.", "destination")

	def _one_request(self, method, hostname, port, path, headers, body, address, deadline):
		context = self.ssl_context or ssl.create_default_context()
		timeout = remaining_timeout(deadline, self.connect_timeout)
		raw = self.connector((address, port), timeout=timeout)
		tls = None
		try:
			peer = self.peer_name(raw) if self.peer_name else raw.getpeername()[0]
			if peer != address:
				raise PrincipalError(
					"The connection destination is not the resolved public address.",
					"destination",
				)
			if not self.allow_private and is_blocked_ip(peer):
				raise PrincipalError("The connection destination is not a public address.", "destination")
			raw.settimeout(remaining_timeout(deadline, self.connect_timeout))
			tls = context.wrap_socket(raw, server_hostname=hostname)
		except PrincipalError:
			raw.close()
			raise
		except ssl.SSLError:
			raw.close()
			raise
		except TimeoutError as exc:
			raw.close()
			raise PrincipalError("The dealer request exceeded the time limit.", "timeout") from exc
		except Exception:
			raw.close()
			raise
		conn = None
		try:
			_set_socket_timeout(tls, deadline, self.read_timeout)
			conn = http.client.HTTPSConnection(
				hostname,
				port=port,
				timeout=remaining_timeout(deadline, self.read_timeout),
				context=context,
			)
			conn.sock = tls
			request_headers = {"Host": hostname if port == 443 else f"{hostname}:{port}", "Connection": "close"}
			request_headers.update(headers)
			_set_socket_timeout(tls, deadline, self.read_timeout)
			conn.request(method, path, body=body, headers=request_headers)
			_set_socket_timeout(tls, deadline, self.read_timeout)
			try:
				response = conn.getresponse()
			except TimeoutError as exc:
				raise PrincipalError("The dealer request exceeded the time limit.", "timeout") from exc
			except http.client.BadStatusLine as exc:
				raise PrincipalError("The dealer response was not valid HTTP.", "framing") from exc
			except http.client.HTTPException as exc:
				raise PrincipalError("The dealer response was not valid HTTP.", "framing") from exc
			except Exception as exc:
				raise PrincipalError("The dealer response was not valid HTTP.", "framing") from exc
			status = response.status
			_assert_response_framing(response)
			response_headers = {key.lower(): value for key, value in response.getheaders()}
			if status in range(300, 400) or response_headers.get("location"):
				raise PrincipalError("The dealer site redirected to another address.", "redirect")
			body_bytes = _read_bounded(response, deadline, self.read_timeout, tls)
			_assert_complete_body(response, response_headers, body_bytes)
			return status, response_headers, body_bytes
		finally:
			if conn is not None:
				conn.close()
			elif tls is not None:
				tls.close()


def default_transport():
	return HardenedHTTPSTransport()


def _assert_absolute_path(path):
	text = clean(path)
	if not text.startswith("/") or text.startswith("//") or "://" in text:
		raise PrincipalError("The connector uses fixed API paths only.", "configuration")
	if any(mark in text for mark in (" ", "\r", "\n", "\\")):
		raise PrincipalError("The connector uses fixed API paths only.", "configuration")
	return text


def _set_socket_timeout(sock, deadline, fallback):
	if sock is None:
		remaining_timeout(deadline, fallback)
		return
	sock.settimeout(remaining_timeout(deadline, fallback))


def _header_values(response, name):
	headers = getattr(response, "headers", None)
	if headers is None:
		return []
	if hasattr(headers, "get_all"):
		return list(headers.get_all(name) or [])
	value = headers.get(name)
	return [value] if value is not None else []


def _assert_response_framing(response):
	lengths = _header_values(response, "Content-Length")
	encodings = _header_values(response, "Transfer-Encoding")
	if len(lengths) > 1:
		raise PrincipalError("The dealer response used conflicting length headers.", "framing")
	if lengths:
		text = str(lengths[0]).strip()
		if not text.isdigit():
			raise PrincipalError("The dealer response used an invalid Content-Length.", "framing")
		if int(text) > MAX_RESPONSE_BYTES:
			raise PrincipalError("The dealer response exceeded the size limit.", "oversized")
	if len(encodings) > 1:
		raise PrincipalError("The dealer response used ambiguous Transfer-Encoding.", "framing")
	if encodings:
		encoding = str(encodings[0]).strip().lower()
		if encoding != "chunked" or "," in encoding:
			raise PrincipalError("The dealer response used ambiguous Transfer-Encoding.", "framing")
		if lengths:
			raise PrincipalError("The dealer response used conflicting length headers.", "framing")


def _read_bounded(response, deadline, read_timeout, sock=None):
	chunks = []
	total = 0
	while True:
		if response.fp is None:
			break
		_set_socket_timeout(sock, deadline, read_timeout)
		try:
			reader = getattr(response, "read1", None) or response.read
			chunk = reader(1024)
		except http.client.IncompleteRead as exc:
			raise PrincipalError("The dealer response was incomplete.", "incomplete") from exc
		except TimeoutError as exc:
			raise PrincipalError("The dealer request exceeded the time limit.", "timeout") from exc
		except http.client.HTTPException as exc:
			raise PrincipalError("The dealer response was not valid HTTP.", "framing") from exc
		except Exception as exc:
			raise PrincipalError("The dealer response was not valid HTTP.", "framing") from exc
		if not chunk:
			break
		total += len(chunk)
		if total > MAX_RESPONSE_BYTES:
			raise PrincipalError("The dealer response exceeded the size limit.", "oversized")
		chunks.append(chunk)
		remaining_timeout(deadline, read_timeout)
	return b"".join(chunks)


def _assert_complete_body(response, headers, body):
	length = headers.get("content-length")
	if length is not None:
		text = str(length).strip()
		if not text.isdigit():
			raise PrincipalError("The dealer response used an invalid Content-Length.", "framing")
		if int(text) != len(body):
			raise PrincipalError("The dealer response was incomplete.", "incomplete")
	if getattr(response, "length", None) not in (None, 0) and response.length != 0:
		if response.length:
			raise PrincipalError("The dealer response was incomplete.", "incomplete")
