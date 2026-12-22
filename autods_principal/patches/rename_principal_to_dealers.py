# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Move an installed Principal module onto Dealers."""

import frappe

OLD = "Principal"
NEW = "Dealers"
MODULE_TABLES = ("DocType", "Report", "Workspace", "Sidebar", "Desktop Icon", "Page")
DESK_DOCTYPES = ("Workspace", "Sidebar", "Desktop Icon")


def execute():
	_rename_module_def()
	for doctype in MODULE_TABLES:
		_set_module(doctype)
	_rename_desk()
	_retarget_links()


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


def _rename_desk():
	for doctype in DESK_DOCTYPES:
		if not frappe.db.exists(doctype, OLD):
			continue
		if frappe.db.exists(doctype, NEW):
			frappe.delete_doc(doctype, OLD, force=True, ignore_permissions=True)
			continue
		frappe.rename_doc(doctype, OLD, NEW, force=True)


def _retarget_links():
	if frappe.db.table_exists("Sidebar Item") and frappe.db.has_column("Sidebar Item", "link_to"):
		frappe.db.sql(
			"update `tabSidebar Item` set link_to=%s where link_to=%s and link_type=%s",
			(NEW, OLD, "Workspace"),
		)
	if frappe.db.table_exists("Desktop Icon") and frappe.db.has_column("Desktop Icon", "link_to"):
		frappe.db.sql(
			"update `tabDesktop Icon` set link_to=%s where link_to=%s",
			(NEW, OLD),
		)
		if frappe.db.has_column("Desktop Icon", "label"):
			frappe.db.sql(
				"update `tabDesktop Icon` set label=%s where label=%s and name=%s",
				(NEW, OLD, NEW),
			)
