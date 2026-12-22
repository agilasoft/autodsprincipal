# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Move an installed Dealer Network module onto Dealers.

Dealer Network was shipped in this app's modules.txt, so its Module Def is not
custom. Frappe refuses rename_doc on a non-custom Module Def. Point DocTypes,
pages, and links at Dealers, which this app now ships, then drop the old
Module Def. Document rows stay in their tables.
"""

import frappe

OLD = "Dealer Network"
NEW = "Dealers"
MODULE_TABLES = ("DocType", "Report", "Workspace", "Sidebar", "Desktop Icon", "Page")
LINK_TABLES = (
	("Sidebar Item", "link_to"),
	("Desktop Icon", "link_to"),
	("Workspace Link", "link_to"),
	("Workspace Shortcut", "link_to"),
)


def execute():
	if not frappe.db.exists("Module Def", OLD) and not _legacy_rows_exist():
		return
	_ensure_module()
	for doctype in MODULE_TABLES:
		_set_module(doctype)
	_retarget_links()
	_drop_legacy_desk()
	_drop_legacy_module_def()


def _legacy_rows_exist():
	for doctype in MODULE_TABLES:
		if not frappe.db.table_exists(doctype) or not frappe.db.has_column(doctype, "module"):
			continue
		if frappe.db.exists(doctype, {"module": OLD}):
			return True
	return False


def _ensure_module():
	if frappe.db.exists("Module Def", NEW):
		return
	frappe.get_doc(
		{
			"doctype": "Module Def",
			"module_name": NEW,
			"app_name": "autods_principal",
		}
	).insert(ignore_permissions=True)


def _set_module(doctype):
	if not frappe.db.table_exists(doctype):
		return
	if not frappe.db.has_column(doctype, "module"):
		return
	frappe.db.sql(f"update `tab{doctype}` set module=%s where module=%s", (NEW, OLD))


def _retarget_links():
	for doctype, fieldname in LINK_TABLES:
		if not frappe.db.table_exists(doctype) or not frappe.db.has_column(doctype, fieldname):
			continue
		frappe.db.sql(
			f"update `tab{doctype}` set `{fieldname}`=%s where `{fieldname}`=%s",
			(NEW, OLD),
		)
	if frappe.db.table_exists("Desktop Icon") and frappe.db.has_column("Desktop Icon", "label"):
		frappe.db.sql(
			"update `tabDesktop Icon` set label=%s where label=%s",
			(NEW, OLD),
		)


def _drop_legacy_desk():
	for doctype in ("Workspace", "Sidebar", "Desktop Icon"):
		if frappe.db.exists(doctype, OLD):
			frappe.delete_doc(doctype, OLD, force=True, ignore_permissions=True)


def _drop_legacy_module_def():
	if not frappe.db.exists("Module Def", OLD):
		return
	if not frappe.db.exists("Module Def", NEW):
		return
	frappe.delete_doc("Module Def", OLD, force=True, ignore_permissions=True)
