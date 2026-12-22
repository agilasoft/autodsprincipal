# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Create the principal Role records. Do not assign them to a user."""

import frappe

ROLE_NAMES = (
	"Principal Administrator",
	"Principal Network Manager",
	"Principal Warranty",
	"Principal Auditor",
)


def after_install():
	ensure_roles()


def after_migrate():
	ensure_roles()
	from autods_principal.patches.rename_dealer_network_to_dealer_mgt import execute
	from autods_principal.patches.rename_principal_settings import execute as rename_settings
	from autods_principal.patches.rename_principal_to_dealers import execute as rename_dealers

	execute()
	rename_dealers()
	rename_settings()


def ensure_roles():
	for role_name in ROLE_NAMES:
		if frappe.db.exists("Role", role_name):
			continue
		frappe.get_doc({"doctype": "Role", "role_name": role_name, "desk_access": 1}).insert()
