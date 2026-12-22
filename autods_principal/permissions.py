# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Row access for Dealers and Support documents.

First-slice principal staff see every dealer. A user with none of those roles
sees no dealer row. Later dealer-scoped users stay behind this same gate.
"""

import frappe

STAFF_ROLES = {
	"System Manager",
	"Principal Administrator",
	"Principal Network Manager",
	"Principal Warranty",
	"Principal Auditor",
}


def _is_staff(user):
	if not user or user == "Guest":
		return False
	if user == "Administrator":
		return True
	return bool(STAFF_ROLES.intersection(frappe.get_roles(user)))


def network_dealer_query(user):
	if _is_staff(user):
		return ""
	return "1=0"


def dealer_document_query(user):
	if _is_staff(user):
		return ""
	return "1=0"


def has_dealer_permission(doc, user=None, permission_type=None):
	return _is_staff(user or frappe.session.user)
