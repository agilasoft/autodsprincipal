# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from autods_principal.autods_remote import fetch_export, logged_user, redact_secrets, require_https_url
from autods_principal.dealer_mgt.autods_apply import apply_rows
from autods_principal.dealer_mgt.lookup import dealer_row
from autods_principal.dealer_mgt.sync_log import mark_successful_sync, write_sync_log
from autods_principal.rules import (
	PASSWORD_REPLACED,
	PrincipalError,
	clean,
	credentials_bound_to,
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
			"credential_destination": self.credential_destination or self.autods_url,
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

	def _bind_credentials(self, previous):
		replaced = False
		for field in ("api_key", "api_secret"):
			present = False
			if previous:
				try:
					present = bool(previous.get_password(field, raise_exception=False))
				except Exception:
					present = False
			elif self.get(field):
				present = False
			if password_save_action(self.get(field), present or bool(previous)) == PASSWORD_REPLACED:
				replaced = True
		if replaced or self.is_new():
			self.credential_destination = self.autods_url
			return
		if previous:
			self.credential_destination = previous.get("credential_destination") or previous.get("autods_url")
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
	def pull_export(self):
		self.check_permission("write")
		payload = self.connection_payload()
		secrets = (payload["api_key"], payload["api_secret"])
		try:
			if not self.enabled:
				raise PrincipalError("The Dealer Connection is not enabled.")
			if not credentials_bound_to(payload["autods_url"], payload.get("credential_destination")):
				raise PrincipalError("Stored credentials are not authorized for this endpoint.")
			export = fetch_export(payload)
			result = apply_rows(self.dealer, export, allow_empty=True, idempotent=True)
			if result.get("rejected"):
				write_sync_log(
					direction="Pull",
					dealer=self.dealer,
					document_type="Dealer Connection",
					local_name=self.name,
					outcome="Failed",
					message="Accepted {0}, rejected {1}.".format(result.get("accepted"), result.get("rejected")),
					secrets=secrets,
				)
			else:
				write_sync_log(
					direction="Pull",
					dealer=self.dealer,
					document_type="Dealer Connection",
					local_name=self.name,
					outcome="Success",
					message="Accepted {0} of {1}.".format(result.get("accepted"), result.get("row_count")),
					secrets=secrets,
				)
				mark_successful_sync(self.dealer)
			return result
		except PrincipalError as exc:
			message = redact_secrets(str(exc), secrets)
			write_sync_log(
				direction="Pull",
				dealer=self.dealer,
				document_type="Dealer Connection",
				local_name=self.name,
				outcome="Failed",
				message=message,
				secrets=secrets,
			)
			frappe.throw(_(message))
