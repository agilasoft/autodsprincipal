# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Move Make and Dealer Mgt Settings onto the OEM Setup module."""

import frappe

MODULE = "OEM Setup"
SETUP_DOCTYPES = ("Make", "Dealer Mgt Settings")


def execute():
	_ensure_module()
	for name in SETUP_DOCTYPES:
		if not frappe.db.exists("DocType", name):
			continue
		if frappe.db.get_value("DocType", name, "module") == MODULE:
			continue
		frappe.db.set_value("DocType", name, "module", MODULE, update_modified=False)


def _ensure_module():
	if frappe.db.exists("Module Def", MODULE):
		return
	frappe.get_doc(
		{
			"doctype": "Module Def",
			"module_name": MODULE,
			"app_name": "autods_principal",
		}
	).insert(ignore_permissions=True)
