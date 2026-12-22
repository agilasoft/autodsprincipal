# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Keep one Dealers module in place of Dealer Mgt."""

import frappe

OLD = "Dealer Mgt"
NEW = "Dealers"
MODULE_TABLES = ("DocType", "Report", "Workspace", "Sidebar", "Desktop Icon", "Page")
DESK_DOCTYPES = ("Workspace", "Sidebar", "Desktop Icon")


def execute():
	_rename_module_def()
	for doctype in MODULE_TABLES:
		_set_module(doctype)
	_drop_legacy_desk()


def _rename_module_def():
	if not frappe.db.exists("Module Def", OLD):
		return
	if frappe.db.exists("Module Def", NEW):
		frappe.db.sql("update `tabDocType` set module=%s where module=%s", (NEW, OLD))
		frappe.delete_doc("Module Def", OLD, force=True, ignore_permissions=True)
		return
	frappe.rename_doc("Module Def", OLD, NEW, force=True)


def _set_module(doctype):
	if not frappe.db.table_exists(doctype):
		return
	if not frappe.db.has_column(doctype, "module"):
		return
	frappe.db.sql(f"update `tab{doctype}` set module=%s where module=%s", (NEW, OLD))


def _drop_legacy_desk():
	for doctype in DESK_DOCTYPES:
		if frappe.db.exists(doctype, OLD):
			frappe.delete_doc(doctype, OLD, force=True, ignore_permissions=True)
