# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Rename the app desk icon to Dealers."""

import frappe

OLD = "AutoDS Principal"
NEW = "Dealers"


def execute():
	if not frappe.db.table_exists("Desktop Icon"):
		return
	if frappe.db.exists("Desktop Icon", OLD):
		if frappe.db.exists("Desktop Icon", NEW):
			frappe.delete_doc("Desktop Icon", OLD, force=True, ignore_permissions=True)
		else:
			frappe.rename_doc("Desktop Icon", OLD, NEW, force=True)
	if frappe.db.exists("Desktop Icon", NEW) and frappe.db.has_column("Desktop Icon", "label"):
		frappe.db.set_value("Desktop Icon", NEW, "label", NEW, update_modified=False)
