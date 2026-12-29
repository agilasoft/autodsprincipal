# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import time

import frappe
from frappe import _
from frappe.model.document import Document

from autods_principal.autods_remote import (
	diagnose_remote_identity,
	fetch_export,
	logged_user,
	redact_secrets,
	require_https_url,
)
from autods_principal.dealer_mgt.export_preview import preview_remote_export as build_preview_remote_export
from autods_principal.dealer_mgt.export_retrieve import (
	retrieve_remote_export as build_retrieve_remote_export,
	retrieve_remote_export_diagnostics as build_retrieve_remote_export_diagnostics,
)
from autods_principal.dealer_mgt.import_run import current_trigger, remember_sync_result, run_logged_import
from autods_principal.dealer_mgt.lookup import dealer_row, preview_local_snapshot
from autods_principal.dealer_mgt.sync_log import persist_import_failure, write_sync_log
from autods_principal.dealer_mgt.sync_result import (
	ImportInterrupted,
	SyncExecutionError,
	build_import_result,
	new_execution_id,
	reason_code_for,
)
from autods_principal.rules import (
	PASSWORD_REPLACED,
	PrincipalError,
	clean,
	credentials_bound_to,
	next_credential_destination,
	password_save_action,
)


class DealerConnection(Document):
	def validate(self):
		dealer = dealer_row(self.dealer)
		if not dealer:
			frappe.throw(_("Dealer was not found."))
		if clean(dealer.participation) != "On AutoDS":
			frappe.throw(_("Only an On AutoDS dealer may have a Dealer Connection."))
		try:
			self.autods_url = require_https_url(self.autods_url)
		except PrincipalError as exc:
			frappe.throw(_(str(exc)))
		previous = None if self.is_new() else self.get_doc_before_save()
		self._bind_credentials(previous)
		if previous:
			url_changed = clean(previous.get("autods_url")) != clean(self.autods_url)
			creds_changed = self._credentials_changed(previous)
			if url_changed or creds_changed:
				self.last_connect_ok = 0
				self.last_connect_message = ""

	def connection_payload(self):
		return {
			"autods_url": self.autods_url,
			"api_key": self.get_password("api_key") if self.api_key else "",
			"api_secret": self.get_password("api_secret") if self.api_secret else "",
			"credential_destination": self.credential_destination or "",
		}

	def _credentials_changed(self, previous):
		for field in ("api_key", "api_secret"):
			present = False
			if previous:
				try:
					present = bool(previous.get_password(field, raise_exception=False))
				except Exception:
					present = False
			if password_save_action(self.get(field), present) != "unchanged":
				return True
		return False

	def _password_action(self, previous, field):
		present = False
		if previous:
			try:
				present = bool(previous.get_password(field, raise_exception=False))
			except Exception:
				present = False
		return password_save_action(self.get(field), present)

	def _password_will_be_present(self, previous, field):
		action = self._password_action(previous, field)
		if action == "replaced":
			return True
		if action == "removed":
			return False
		if not previous:
			return False
		try:
			return bool(previous.get_password(field, raise_exception=False))
		except Exception:
			return False

	def _bind_credentials(self, previous):
		self.credential_destination = next_credential_destination(
			current_endpoint=clean(self.autods_url),
			previous_endpoint=clean(previous.get("autods_url")) if previous else "",
			previous_destination=clean(previous.get("credential_destination")) if previous else "",
			key_action=self._password_action(previous, "api_key"),
			secret_action=self._password_action(previous, "api_secret"),
			key_present=self._password_will_be_present(previous, "api_key"),
			secret_present=self._password_will_be_present(previous, "api_secret"),
		)
		if not credentials_bound_to(self.autods_url, self.credential_destination):
			self.last_connect_ok = 0

	@frappe.whitelist()
	def connect(self):
		self.check_permission("write")
		payload = self.connection_payload()
		secrets = (payload["api_key"], payload["api_secret"])
		try:
			if not self.enabled:
				raise PrincipalError("The Dealer Connection is not enabled.")
			if not payload["api_key"] or not payload["api_secret"]:
				raise PrincipalError("API Key and API Secret are required.")
			if not credentials_bound_to(payload["autods_url"], payload.get("credential_destination")):
				raise PrincipalError("Stored credentials are not authorized for this endpoint.")
			user = logged_user(payload)
			if not user:
				raise PrincipalError("AutoDS login failed.")
			export = fetch_export(payload)
			dealer = dealer_row(self.dealer)
			if clean(export.get("site_identifier")) != clean(dealer.site_identifier):
				raise PrincipalError("The export site identifier does not match this dealer.")
			self.last_connect_ok = 1
			self.last_connect_message = "Connected."
			self.save()
			write_sync_log(
				direction="Connect",
				dealer=self.dealer,
				document_type="Dealer Connection",
				local_name=self.name,
				outcome="Success",
				message="Connected as {0}.".format(user),
				secrets=secrets,
			)
			return "Connected."
		except PrincipalError as exc:
			message = redact_secrets(str(exc), secrets)
			self.last_connect_ok = 0
			self.last_connect_message = message
			self.save()
			write_sync_log(
				direction="Connect",
				dealer=self.dealer,
				document_type="Dealer Connection",
				local_name=self.name,
				outcome="Failed",
				message=message,
				secrets=secrets,
			)
			frappe.throw(_(message))

	@frappe.whitelist()
	def diagnose_remote_settings(self):
		_require_authenticated()
		self.check_permission("read")
		self.check_permission("write")
		if self.is_new() or not self.name or not frappe.db.exists("Dealer Connection", self.name):
			frappe.throw(_("Save the Dealer Connection before diagnosing remote settings."))
		doc = frappe.get_doc("Dealer Connection", self.name)
		doc.check_permission("read")
		doc.check_permission("write")
		dealer = dealer_row(doc.dealer)
		if not dealer:
			frappe.throw(_("Dealer was not found."))
		dealer.check_permission("read")
		payload = doc.connection_payload()
		return diagnose_remote_identity(
			payload,
			expected_site=dealer.site_identifier,
			expected_dealer_code=dealer.dealer_code,
			enabled=bool(doc.enabled),
		)

	@frappe.whitelist()
	def preview_remote_export(self):
		_require_authenticated()
		self.check_permission("read")
		self.check_permission("write")
		if self.is_new() or not self.name or not frappe.db.exists("Dealer Connection", self.name):
			frappe.throw(_("Save the Dealer Connection before previewing the remote export."))
		doc = frappe.get_doc("Dealer Connection", self.name)
		doc.check_permission("read")
		doc.check_permission("write")
		dealer = dealer_row(doc.dealer)
		if not dealer:
			frappe.throw(_("Dealer was not found."))
		dealer.check_permission("read")
		payload = doc.connection_payload()
		snapshot = preview_local_snapshot(doc.dealer)
		return build_preview_remote_export(
			payload,
			snapshot,
			enabled=bool(doc.enabled),
		)

	@frappe.whitelist()
	def get_remote_export(self):
		_require_authenticated()
		self.check_permission("read")
		self.check_permission("write")
		if self.is_new() or not self.name or not frappe.db.exists("Dealer Connection", self.name):
			frappe.throw(_("Save the Dealer Connection before retrieving the remote export."))
		doc = frappe.get_doc("Dealer Connection", self.name)
		doc.check_permission("read")
		doc.check_permission("write")
		dealer = dealer_row(doc.dealer)
		if not dealer:
			frappe.throw(_("Dealer was not found."))
		dealer.check_permission("read")
		payload = doc.connection_payload()
		return build_retrieve_remote_export(
			payload,
			dealer=doc.dealer,
			site_identifier=dealer.site_identifier,
			dealer_code=dealer.dealer_code,
			participation=dealer.participation,
			enabled=bool(doc.enabled),
		)

	@frappe.whitelist()
	def get_remote_export_diagnostics(self):
		_require_authenticated()
		self.check_permission("read")
		self.check_permission("write")
		if self.is_new() or not self.name or not frappe.db.exists("Dealer Connection", self.name):
			frappe.throw(_("Save the Dealer Connection before retrieving remote export diagnostics."))
		doc = frappe.get_doc("Dealer Connection", self.name)
		doc.check_permission("read")
		doc.check_permission("write")
		dealer = dealer_row(doc.dealer)
		if not dealer:
			frappe.throw(_("Dealer was not found."))
		dealer.check_permission("read")
		payload = doc.connection_payload()
		return build_retrieve_remote_export_diagnostics(
			payload,
			dealer=doc.dealer,
			site_identifier=dealer.site_identifier,
			dealer_code=dealer.dealer_code,
			participation=dealer.participation,
			enabled=bool(doc.enabled),
		)

	@frappe.whitelist()
	def pull_export(self):
		self.check_permission("write")
		payload = self.connection_payload()
		secrets = (payload["api_key"], payload["api_secret"])
		trigger = current_trigger("Manual Pull")
		execution_id = new_execution_id()
		started_at = _now()
		started_mono = time.monotonic()
		try:
			if not self.enabled:
				raise PrincipalError("The Dealer Connection is not enabled.")
			if not credentials_bound_to(payload["autods_url"], payload.get("credential_destination")):
				raise PrincipalError("Stored credentials are not authorized for this endpoint.")
			export = fetch_export(payload)
		except PrincipalError as exc:
			message = redact_secrets(str(exc), secrets)
			failed = build_import_result(
				results=[],
				execution_id=execution_id,
				technical_status="Failed",
				stats_available=False,
				trigger_type=trigger,
				dealer=self.dealer,
				connection=self.name,
				started_at=started_at,
			)
			failed["completed_at"] = _now()
			failed["duration"] = round(time.monotonic() - started_mono, 3)
			failed["reason_code"] = reason_code_for(exc)
			failed["message"] = message
			persist_import_failure(
				direction="Pull",
				dealer=self.dealer,
				document_type="Dealer Connection",
				local_name=self.name,
				message=message,
				secrets=secrets,
				execution_id=execution_id,
				trigger_type=trigger,
				connection=self.name,
				started_at=failed.get("started_at") or "",
				completed_at=failed.get("completed_at") or "",
				duration=failed.get("duration"),
				result=failed,
				reason_code=failed.get("reason_code") or "",
			)
			remember_sync_result(failed)
			frappe.db.commit()
			frappe.throw(_(message))
		try:
			return run_logged_import(
				dealer=self.dealer,
				payload=export,
				direction="Pull",
				document_type="Dealer Connection",
				local_name=self.name,
				connection=self.name,
				trigger_type=trigger,
				secrets=secrets,
				allow_empty=True,
				idempotent=True,
				commit_on_failure=True,
				execution_id=execution_id,
				started_at=started_at,
				started_mono=started_mono,
			)
		except (PrincipalError, ImportInterrupted, SyncExecutionError) as exc:
			result = getattr(exc, "result", None)
			if isinstance(result, dict) and result:
				remember_sync_result(result)
			frappe.throw(_(redact_secrets(str(exc), secrets)))


def _now():
	try:
		return str(frappe.utils.now_datetime())
	except Exception:
		return ""


def _require_authenticated():
	user = frappe.session.user
	if not user or user == "Guest":
		frappe.throw(_("Authentication is required."), frappe.AuthenticationError)
