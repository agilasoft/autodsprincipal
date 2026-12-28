# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Local HTTPS stub for connector tests. Does not contact dealer sites."""

from __future__ import annotations

import json
import os
import socket
import ssl
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class _Handler(BaseHTTPRequestHandler):
	def log_message(self, format, *args):
		return

	def do_GET(self):
		mode = getattr(self.server, "mode", "ok")
		if mode == "malformed":
			self.wfile.write(b"NOT-HTTP\r\n\r\n")
			return
		if mode == "incomplete":
			self.send_response(200)
			self.send_header("Content-Type", "application/json")
			self.send_header("Content-Length", "40")
			self.end_headers()
			self.wfile.write(b'{"message":')
			return
		if mode == "oversized":
			body = b"x" * 1_000_050
			self.send_response(200)
			self.send_header("Content-Type", "application/json")
			self.send_header("Content-Length", str(len(body)))
			self.end_headers()
			try:
				self.wfile.write(body)
			except (BrokenPipeError, ConnectionResetError, ssl.SSLEOFError):
				return
			return
		if mode == "slow":
			time.sleep(3)
		if mode == "drip":
			body = b'{"message":"pong"}'
			self.send_response(200)
			self.send_header("Content-Type", "application/json")
			self.send_header("Content-Length", str(len(body)))
			self.end_headers()
			try:
				for index in range(len(body)):
					self.wfile.write(body[index : index + 1])
					self.wfile.flush()
					time.sleep(0.35)
			except (BrokenPipeError, ConnectionResetError, ssl.SSLEOFError, TimeoutError):
				return
			return
		if mode == "conflict-length":
			body = b'{"message":"pong"}'
			self.send_response(200)
			self.send_header("Content-Type", "application/json")
			self.send_header("Content-Length", str(len(body)))
			self.send_header("Content-Length", str(len(body) + 4))
			self.end_headers()
			self.wfile.write(body)
			return
		if mode == "invalid-length":
			self.wfile.write(
				b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: abc\r\n\r\n{\"message\":\"pong\"}"
			)
			return
		if mode == "te-and-length":
			body = b'{"message":"pong"}'
			self.wfile.write(
				b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
				b"Transfer-Encoding: chunked\r\n"
				b"Content-Length: " + str(len(body)).encode("ascii") + b"\r\n\r\n"
				b"%x\r\n" % len(body) + body + b"\r\n0\r\n\r\n"
			)
			return
		if mode == "redirect":
			self.send_response(302)
			self.send_header("Location", "https://other.test/api/method/ping")
			self.send_header("Content-Length", "0")
			self.end_headers()
			return
		if mode == "nested":
			nested = {"a": 1}
			for _ in range(40):
				nested = {"a": nested}
			body = json.dumps({"message": nested}).encode("utf-8")
			self.send_response(200)
			self.send_header("Content-Type", "application/json")
			self.send_header("Content-Length", str(len(body)))
			self.end_headers()
			self.wfile.write(body)
			return
		payload = {"message": "pong"}
		if self.path.startswith("/api/method/frappe.auth.get_logged_user"):
			payload = {"message": "api.user@example.com"}
		body = json.dumps(payload).encode("utf-8")
		self.send_response(200)
		self.send_header("Content-Type", "application/json")
		self.send_header("Content-Length", str(len(body)))
		self.end_headers()
		try:
			self.wfile.write(body)
		except (BrokenPipeError, ConnectionResetError, ssl.SSLEOFError):
			return


class _TLSServer(ThreadingHTTPServer):
	def get_request(self):
		sock, addr = self.socket.accept()
		tls = self.ssl_context.wrap_socket(sock, server_side=True)
		return tls, addr


class HTTPSHarness:
	def __init__(self, hostname="dealer.test"):
		self.hostname = hostname
		self.mode = "ok"
		self.port = 0
		self.httpd = None
		self.thread = None
		self.tmpdir = None
		self.cert = None
		self.key = None
		self._previous_ssl = None

	def start(self):
		self.stop()
		self.tmpdir = tempfile.TemporaryDirectory()
		self.cert = str(Path(self.tmpdir.name) / "cert.pem")
		self.key = str(Path(self.tmpdir.name) / "key.pem")
		generated = subprocess.run(
			[
				"openssl",
				"req",
				"-x509",
				"-newkey",
				"rsa:2048",
				"-keyout",
				self.key,
				"-out",
				self.cert,
				"-days",
				"1",
				"-nodes",
				"-subj",
				f"/CN={self.hostname}",
				"-addext",
				f"subjectAltName=DNS:{self.hostname},DNS:localhost,IP:127.0.0.1",
			],
			check=False,
			capture_output=True,
			text=True,
		)
		if generated.returncode != 0 or not Path(self.cert).exists() or not Path(self.key).exists():
			raise RuntimeError("TLS certificate generation failed.")
		self._previous_ssl = os.environ.get("SSL_CERT_FILE")
		os.environ["SSL_CERT_FILE"] = self.cert
		sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
		sock.bind(("127.0.0.1", 0))
		self.port = sock.getsockname()[1]
		sock.close()
		self.httpd = _TLSServer(("127.0.0.1", self.port), _Handler)
		self.httpd.mode = self.mode
		context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
		context.load_cert_chain(self.cert, self.key)
		self.httpd.ssl_context = context
		self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
		self.thread.start()

	def resolver(self, host, port, type=0):
		return [(0, 0, 0, "", ("127.0.0.1", port))]

	def stop(self):
		if self.httpd is not None:
			try:
				self.httpd.socket.settimeout(0.2)
			except OSError:
				pass
			closer = threading.Thread(target=self.httpd.shutdown, daemon=True)
			closer.start()
			closer.join(timeout=2)
			try:
				self.httpd.server_close()
			except OSError:
				pass
			self.httpd = None
		if self.thread is not None:
			self.thread.join(timeout=2)
			self.thread = None
		if self._previous_ssl is None:
			os.environ.pop("SSL_CERT_FILE", None)
		else:
			os.environ["SSL_CERT_FILE"] = self._previous_ssl
		self._previous_ssl = None
		if self.tmpdir is not None:
			self.tmpdir.cleanup()
			self.tmpdir = None

	def __setattr__(self, name, value):
		super().__setattr__(name, value)
		if name == "mode" and getattr(self, "httpd", None) is not None:
			self.httpd.mode = value
