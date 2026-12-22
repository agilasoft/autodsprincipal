# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Principal webhook that AutoDS calls. Dealer records stay in Dealer Mgt."""

import frappe
from frappe import _

from autods_principal.autods_remote import parse_row_list
from autods_principal.dealer_mgt.autods_apply import RECEIVE_ROLES, apply_rows
from autods_principal.dealer_mgt.lookup import dealer_for_export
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


@frappe.whitelist()
def ping():
	_refuse_guest()
	return {"ok": 1, "app": "autods_principal"}


@frappe.whitelist()
def receive_export(site_identifier=None, dealer=None, deliveries=None, claims=None):
	_require_receive_role()
	try:
		delivery_rows = parse_row_list(deliveries, "Deliveries")
		claim_rows = parse_row_list(claims, "Claims")
		dealer_doc = dealer_for_export(
			dealer=clean(dealer),
			site_identifier=clean(site_identifier),
		)
		return apply_rows(
			dealer_doc.name,
			{
				"site_identifier": clean(site_identifier) or dealer_doc.site_identifier,
				"deliveries": delivery_rows,
				"claims": claim_rows,
			},
			allow_empty=True,
			idempotent=True,
		)
	except PrincipalError as exc:
		frappe.throw(_(str(exc)))
