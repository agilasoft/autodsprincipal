# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import hashlib

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, now_datetime

from autods_principal.integrations.dealer_client import DealerClient, sanitize_payload
from autods_principal.rules import (
	ACTIVE,
	CONNECTED,
	FAILED,
	INTEGRATION_ROLES,
	NOT_TESTED,
	OFF_AUTODS,
	ON_AUTODS,
	PASSWORD_REMOVED,
	PASSWORD_REPLACED,
	PASSWORD_UNCHANGED,
	PrincipalError,
	clean,
	company_map_key,
	evaluate_dealer,
	evaluate_dealer_connection,
	next_credential_destination,
	password_save_action,
)

STATUS_FIELDS = (
	"connection_status",
	"last_connection_test",
	"last_successful_sync",
	"last_connection_error",
	"connection_failure_category",
	"connection_revision",
	"credential_destination",
)
PASSWORD_FIELDS = ("api_key", "api_secret")
CONNECTION_EDIT_FIELDS = (
	"site_identifier",
	"api_key",
	"api_secret",
	"enable_integration",
	"company_map",
	"participation",
	"status",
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
		password_actions = self._password_actions(previous)
		self._restore_connection_metadata(previous)
		self._require_connection_authorization(previous, password_actions)
		credentials_changed = any(action != PASSWORD_UNCHANGED for action in password_actions.values())
		destination = self._next_credential_destination(previous, password_actions)
		try:
			connection = evaluate_dealer_connection(
				participation=self.participation,
				status=self.status,
				site_identifier=self.site_identifier,
				enable_integration=self.enable_integration,
				has_api_key=self._password_will_be_present("api_key", password_actions),
				has_api_secret=self._password_will_be_present("api_secret", password_actions),
				connection_status=self.connection_status,
				company_map=self.company_map,
				previous=_previous_connection(previous),
				credentials_changed=credentials_changed,
				credential_destination=destination,
			)
		except PrincipalError as exc:
			frappe.throw(_(str(exc)))
		self.api_base_url = connection["api_base_url"]
		self.enable_integration = connection["enable_integration"]
		if connection["connection_status"] == NOT_TESTED and clean(self.connection_status) != NOT_TESTED:
			self.connection_status = NOT_TESTED
			self.last_connection_error = ""
			self.connection_failure_category = ""
		else:
			self.connection_status = connection["connection_status"] or NOT_TESTED
		if not self.connection_status:
			self.connection_status = NOT_TESTED
		self.credential_destination = destination
		self.connection_revision = _next_revision(previous, self, credentials_changed)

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
		revision = cint(doc.connection_revision)
		snapshot = _connection_snapshot(doc)
		client = DealerClient.from_dealer(doc)
		result = client.test_connection()
		return persist_connection_test(doc.name, revision, snapshot, result, client.secrets)

	def _restore_connection_metadata(self, previous):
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
		self.connection_failure_category = ""
		self.connection_revision = 0
		self.credential_destination = ""

	def _password_actions(self, previous):
		actions = {}
		for field in PASSWORD_FIELDS:
			previously_present = _stored_password_present(previous, field) if previous else False
			actions[field] = password_save_action(self.get(field), previously_present)
		return actions

	def _password_will_be_present(self, field, actions):
		action = actions.get(field)
		if action == PASSWORD_REPLACED:
			return True
		if action == PASSWORD_REMOVED:
			return False
		if self.is_new() or not self.name:
			return False
		return _stored_password_present(self, field)

	def _next_credential_destination(self, previous, password_actions):
		if clean(self.participation) != ON_AUTODS:
			return ""
		return next_credential_destination(
			current_endpoint=clean(self.site_identifier),
			previous_endpoint=clean(previous.get("site_identifier")) if previous else "",
			previous_destination=clean(previous.get("credential_destination")) if previous else "",
			key_action=password_actions.get("api_key"),
			secret_action=password_actions.get("api_secret"),
			key_present=self._password_will_be_present("api_key", password_actions),
			secret_present=self._password_will_be_present("api_secret", password_actions),
		)

	def _require_connection_authorization(self, previous, password_actions):
		if not _connection_fields_changed(self, previous, password_actions):
			return
		_require_authenticated()
		_require_integration_manager()


def persist_connection_test(name, revision, snapshot, result, secrets):
	"""Persist a finished test only when the captured revision is still current.

	The row lock is taken after the remote call. Verification and persistence
	share one transaction. A failed test also turns Enable Integration off.
	"""
	frappe.db.get_value("Network Dealer", name, "name", for_update=True)
	fresh = frappe.get_doc("Network Dealer", name)
	fresh.reload()
	if cint(fresh.connection_revision) != cint(revision) or _connection_snapshot(fresh) != snapshot:
		stale = {
			"ok": 0,
			"status": clean(fresh.connection_status) or NOT_TESTED,
			"checks": result.get("checks") or {},
			"error": "The dealer configuration changed during the connection test.",
			"failure_category": "stale",
			"enable_integration": cint(fresh.enable_integration),
		}
		return sanitize_payload(stale, secrets)
	ok = bool(result.get("ok"))
	status = CONNECTED if ok else FAILED
	error = "" if ok else clean(result.get("error"))
	category = "" if ok else clean(result.get("failure_category")) or "configuration"
	values = {
		"connection_status": status,
		"last_connection_test": now_datetime(),
		"last_connection_error": error,
		"connection_failure_category": category,
	}
	if not ok:
		values["enable_integration"] = 0
	frappe.db.set_value("Network Dealer", name, values, update_modified=True)
	result["status"] = status
	result["error"] = error
	result["failure_category"] = category
	result["enable_integration"] = 0 if not ok else cint(fresh.enable_integration)
	return sanitize_payload(result, secrets)


def _previous_connection(previous):
	if not previous:
		return None
	return {
		"site_identifier": previous.get("site_identifier"),
		"company_map": previous.get("company_map"),
		"enable_integration": previous.get("enable_integration"),
		"connection_status": previous.get("connection_status"),
		"participation": previous.get("participation"),
		"status": previous.get("status"),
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
		cint(doc.connection_revision),
		clean(doc.credential_destination),
	)


def _stored_password_present(doc, field):
	if not doc:
		return False
	try:
		return bool(doc.get_password(field, raise_exception=False))
	except Exception:
		return False


def _next_revision(previous, doc, credentials_changed):
	if not previous:
		return 1
	changed = credentials_changed or _connection_config_tuple(previous) != _connection_config_tuple(doc)
	current = cint(previous.get("connection_revision"))
	return current + 1 if changed else current


def _connection_config_tuple(doc):
	getter = doc.get if hasattr(doc, "get") else lambda field: getattr(doc, field, None)
	return (
		clean(getter("participation")),
		clean(getter("status")),
		clean(getter("site_identifier")),
		company_map_key(getter("company_map")),
	)


def _connection_fields_changed(doc, previous, password_actions):
	if any(action != PASSWORD_UNCHANGED for action in password_actions.values()):
		return True
	if cint(doc.enable_integration) != cint(previous.get("enable_integration") if previous else 0):
		return True
	if not previous:
		return bool(
			clean(doc.site_identifier)
			or cint(doc.enable_integration)
			or doc.company_map
		)
	return _connection_config_tuple(previous) != _connection_config_tuple(doc)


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
