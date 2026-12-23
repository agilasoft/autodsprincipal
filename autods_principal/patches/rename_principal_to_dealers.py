# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Keep the Principal module. Move leftover dealer records onto Dealers.

Principal is a current module, with its workspace, sidebar, icon, and
dashboards. Do not rename or delete Module Def Principal, and do not rename
or delete the Principal desk records. Dealer DocTypes, reports, and pages
that still name Principal move to Dealers. Later patches then place Make,
Dealer Mgt Settings, and warranty records on OEM Setup and Support.
"""

import frappe

OLD = "Principal"
NEW = "Dealers"
DEALER_TABLES = ("DocType", "Report", "Page")


def execute():
	_ensure_module(NEW)
	_ensure_module(OLD)
	for doctype in DEALER_TABLES:
		_set_module(doctype)


def _ensure_module(module_name):
	if frappe.db.exists("Module Def", module_name):
		return
	frappe.get_doc(
		{
			"doctype": "Module Def",
			"module_name": module_name,
			"app_name": "autods_principal",
		}
	).insert(ignore_permissions=True)


def _set_module(doctype):
	if not frappe.db.table_exists(doctype):
		return
	if not frappe.db.has_column(doctype, "module"):
		return
	frappe.db.sql(f"update `tab{doctype}` set module=%s where module=%s", (NEW, OLD))
