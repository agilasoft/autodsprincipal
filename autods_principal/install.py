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
	from autods_principal.patches.merge_dealer_mgt_into_dealers import execute as merge_dealers
	from autods_principal.patches.move_setup_to_oem_setup import execute as move_setup
	from autods_principal.patches.move_warranty_to_support import execute as move_support
	from autods_principal.patches.rename_dealer_network_to_dealer_mgt import execute
	from autods_principal.patches.rename_desk_icon_to_dealers import execute as rename_icon
	from autods_principal.patches.rename_principal_settings import execute as rename_settings
	from autods_principal.patches.mark_legacy_sync_log_stats import execute as mark_legacy_sync_logs
	from autods_principal.patches.rename_principal_to_dealers import execute as rename_dealers

	execute()
	rename_dealers()
	rename_settings()
	merge_dealers()
	move_setup()
	move_support()
	rename_icon()
	mark_legacy_sync_logs()


def ensure_roles():
	for role_name in ROLE_NAMES:
		if frappe.db.exists("Role", role_name):
			continue
		frappe.get_doc({"doctype": "Role", "role_name": role_name, "desk_access": 1}).insert()
