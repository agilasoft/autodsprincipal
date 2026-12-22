# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import hashlib

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

from autods_principal.integrations.dealer_client import DealerClient, sanitize_payload
from autods_principal.rules import (
	ACTIVE,
	CONNECTED,
	FAILED,
	INTEGRATION_ROLES,
	NOT_TESTED,
	OFF_AUTODS,
	ON_AUTODS,
	PrincipalError,
	clean,
	company_map_key,
	evaluate_dealer,
	evaluate_dealer_connection,
)

PASSWORD_MASK = set("*")
STATUS_FIELDS = (
	"connection_status",
	"last_connection_test",
	"last_successful_sync",
	"last_connection_error",
)


class NetworkDealer(Document):
	def validate(self):
		try:
			values = evaluate_dealer(
				dealer_code=self.dealer_code,
				legal_name=self.legal_name,
				participation=self.participation,
				status=self.status,
				site_identifier=self.site_identifier,
			)
		except PrincipalError as exc:
			frappe.throw(_(str(exc)))
		self.update(values)
		if self.participation == OFF_AUTODS:
			self.company_map = []
		previous = None if self.is_new() else self.get_doc_before_save()
		self._restore_connection_metadata(previous)
		credentials_changed = self._credentials_changed(previous)
		try:
			connection = evaluate_dealer_connection(
				participation=self.participation,
				status=self.status,
				site_identifier=self.site_identifier,
				enable_integration=self.enable_integration,
				has_api_key=self._password_present("api_key"),
				has_api_secret=self._password_present("api_secret"),
				connection_status=self.connection_status,
				company_map=self.company_map,
				previous=_previous_connection(previous),
				credentials_changed=credentials_changed,
			)
		except PrincipalError as exc:
			frappe.throw(_(str(exc)))
		self.api_base_url = connection["api_base_url"]
		self.enable_integration = connection["enable_integration"]
		if connection["connection_status"] == NOT_TESTED and clean(self.connection_status) == CONNECTED:
			self.connection_status = NOT_TESTED
			self.last_connection_error = ""
		else:
			self.connection_status = connection["connection_status"] or NOT_TESTED
		if not self.connection_status:
			self.connection_status = NOT_TESTED

	@frappe.whitelist()
	def test_connection(self):
		_require_authenticated()
		_require_integration_manager()
		self.check_permission("write")
		if self.is_new() or not self.name or not frappe.db.exists("Network Dealer", self.name):
			frappe.throw(_("Save the Network Dealer before testing the connection."))
		doc = frappe.get_doc("Network Dealer", self.name)
		doc.check_permission("write")
		if clean(doc.participation) != ON_AUTODS:
			frappe.throw(_("Only an On AutoDS dealer can test the connection."))
		if clean(doc.status) != ACTIVE:
			frappe.throw(_("A Suspended or Ended dealer cannot test the connection."))
		if not clean(doc.site_identifier):
			frappe.throw(_("An On AutoDS dealer needs a site identifier."))
		snapshot = _connection_snapshot(doc)
		client = DealerClient.from_dealer(doc)
		result = client.test_connection()
		fresh = frappe.get_doc("Network Dealer", doc.name)
		if _connection_snapshot(fresh) != snapshot:
			stale = {
				"ok": 0,
				"status": clean(fresh.connection_status) or NOT_TESTED,
				"checks": result.get("checks") or {},
				"error": "The dealer configuration changed during the connection test.",
			}
			return sanitize_payload(stale, client.secrets)
		status = CONNECTED if result.get("ok") else FAILED
		error = "" if result.get("ok") else clean(result.get("error"))
		frappe.db.set_value(
			"Network Dealer",
			doc.name,
			{
				"connection_status": status,
				"last_connection_test": now_datetime(),
				"last_connection_error": error,
			},
			update_modified=True,
		)
		result["status"] = status
		result["error"] = error
		return sanitize_payload(result, client.secrets)

	def _restore_connection_metadata(self, previous):
		if self.flags.in_connection_test:
			return
		if previous:
			for field in STATUS_FIELDS:
				self.set(field, previous.get(field))
			if not self.connection_status:
				self.connection_status = NOT_TESTED
			return
		self.connection_status = NOT_TESTED
		self.last_connection_test = None
		self.last_successful_sync = None
		self.last_connection_error = ""

	def _credentials_changed(self, previous):
		if not previous:
			return bool(self._plain_password("api_key") or self._plain_password("api_secret"))
		return bool(self._plain_password("api_key") or self._plain_password("api_secret"))

	def _plain_password(self, field):
		value = self.get(field)
		if not value:
			return ""
		text = str(value)
		if text and set(text) <= PASSWORD_MASK:
			return ""
		return text

	def _password_present(self, field):
		if self._plain_password(field):
			return True
		if self.is_new() or not self.name:
			return False
		try:
			return bool(self.get_password(field, raise_exception=False))
		except Exception:
			return bool(self.get(field))


def _previous_connection(previous):
	if not previous:
		return None
	return {
		"site_identifier": previous.get("site_identifier"),
		"company_map": previous.get("company_map"),
		"enable_integration": previous.get("enable_integration"),
		"connection_status": previous.get("connection_status"),
	}


def _connection_snapshot(doc):
	key = ""
	secret = ""
	try:
		key = doc.get_password("api_key", raise_exception=False) or ""
	except Exception:
		key = ""
	try:
		secret = doc.get_password("api_secret", raise_exception=False) or ""
	except Exception:
		secret = ""
	return (
		clean(doc.participation),
		clean(doc.status),
		clean(doc.site_identifier),
		hashlib.sha256(key.encode("utf-8")).hexdigest(),
		hashlib.sha256(secret.encode("utf-8")).hexdigest(),
		company_map_key(doc.company_map),
	)


def _require_authenticated():
	user = frappe.session.user
	if not user or user == "Guest":
		frappe.throw(_("Authentication is required."), frappe.AuthenticationError)


def _require_integration_manager():
	user = frappe.session.user
	if user == "Administrator":
		return
	roles = set(frappe.get_roles(user))
	if not INTEGRATION_ROLES.intersection(roles):
		frappe.throw(_("Not permitted to manage dealer integration."), frappe.PermissionError)
