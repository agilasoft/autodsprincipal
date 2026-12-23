# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Principal webhook that AutoDS calls. Dealer records stay in Dealers."""

import frappe
from frappe import _

from autods_principal.autods_remote import parse_row_list
from autods_principal.dealer_mgt.autods_apply import RECEIVE_ROLES, apply_rows
from autods_principal.dealer_mgt.lookup import dealer_for_export
from autods_principal.dealer_mgt.sync_log import mark_successful_sync, write_sync_log
from autods_principal.rules import PrincipalError, clean

RECEIVE_ROLE_SET = set(RECEIVE_ROLES)


def _refuse_guest():
	if not frappe.session.user or frappe.session.user == "Guest":
		frappe.throw(_("Sign in to call the principal integration."), frappe.AuthenticationError)


def _require_receive_role():
	_refuse_guest()
	if RECEIVE_ROLE_SET.intersection(frappe.get_roles()):
		return
	frappe.throw(_("This role cannot receive an AutoDS export."))


def _rejection_message(result):
	reasons = []
	for item in result.get("exceptions") or []:
		reason = clean(item.get("reason"))
		name = clean(item.get("raw_line"))
		if name and reason:
			reasons.append(name + ": " + reason)
		elif reason:
			reasons.append(reason)
	if reasons:
		return "The AutoDS export was not fully accepted. " + " ".join(reasons)
	return "The AutoDS export was not fully accepted."


@frappe.whitelist()
def ping():
	_refuse_guest()
	return {"ok": 1, "app": "autods_principal"}


@frappe.whitelist()
def receive_export(site_identifier=None, dealer=None, deliveries=None, claims=None):
	_require_receive_role()
	dealer_name = ""
	try:
		delivery_rows = parse_row_list(deliveries, "Deliveries")
		claim_rows = parse_row_list(claims, "Claims")
		dealer_doc = dealer_for_export(
			dealer=clean(dealer),
			site_identifier=clean(site_identifier),
		)
		dealer_name = dealer_doc.name
		result = apply_rows(
			dealer_doc.name,
			{
				"site_identifier": clean(site_identifier) or dealer_doc.site_identifier,
				"deliveries": delivery_rows,
				"claims": claim_rows,
			},
			allow_empty=True,
			idempotent=True,
		)
		if result.get("rejected"):
			write_sync_log(
				direction="In",
				dealer=dealer_name,
				document_type="AutoDS Export",
				local_name=clean(site_identifier),
				outcome="Failed",
				message=_rejection_message(result),
			)
			# Keep accepted drafts, then fail the call so AutoDS can retry the rejected rows.
			frappe.db.commit()
			frappe.throw(_(_rejection_message(result)))
		write_sync_log(
			direction="In",
			dealer=dealer_name,
			document_type="AutoDS Export",
			local_name=clean(site_identifier),
			outcome="Success",
			message="Accepted {0} of {1}.".format(result.get("accepted"), result.get("row_count")),
		)
		if result.get("accepted"):
			mark_successful_sync(dealer_name)
		return result
	except PrincipalError as exc:
		write_sync_log(
			direction="In",
			dealer=dealer_name,
			document_type="AutoDS Export",
			local_name=clean(site_identifier),
			outcome="Failed",
			message=str(exc),
		)
		frappe.throw(_(str(exc)))
