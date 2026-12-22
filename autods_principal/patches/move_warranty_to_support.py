# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Move warranty records onto the Support module. Keep claim decisions on the claim."""

import frappe

MODULE = "Support"
WARRANTY_DOCTYPES = ("Network Warranty Claim", "Recall and Bulletin", "Recall Bulletin Unit")
WARRANTY_REPORTS = ("Claims Awaiting Decision",)
DESK_DOCTYPES = ("Workspace", "Sidebar", "Desktop Icon")


def execute():
	_ensure_module()
	for name in WARRANTY_DOCTYPES:
		_set_module("DocType", name)
	for name in WARRANTY_REPORTS:
		_set_module("Report", name)
	_drop_dealers_warranty_links()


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


def _set_module(doctype, name):
	if not frappe.db.exists(doctype, name):
		return
	if frappe.db.get_value(doctype, name, "module") == MODULE:
		return
	frappe.db.set_value(doctype, name, "module", MODULE, update_modified=False)


def _drop_dealers_warranty_links():
	"""Keep migrate safe when an older Dealers desk still names warranty items."""
	if frappe.db.exists("Workspace", "Dealers") and frappe.db.table_exists("Workspace Link"):
		frappe.db.sql(
			"""
			delete from `tabWorkspace Link`
			where parent=%s and (
				label in (%s, %s, %s)
				or link_to in (%s, %s)
			)
			""",
			(
				"Dealers",
				"Warranty",
				"Network Warranty Claim",
				"Claims Awaiting Decision",
				"Network Warranty Claim",
				"Claims Awaiting Decision",
			),
		)
	if frappe.db.exists("Workspace", "Dealers") and frappe.db.table_exists("Workspace Shortcut"):
		frappe.db.sql(
			"""
			delete from `tabWorkspace Shortcut`
			where parent=%s and link_to in (%s, %s)
			""",
			("Dealers", "Network Warranty Claim", "Claims Awaiting Decision"),
		)
	if frappe.db.table_exists("Sidebar Item"):
		frappe.db.sql(
			"""
			delete from `tabSidebar Item`
			where parent=%s and (
				label in (%s, %s, %s)
				or link_to in (%s, %s)
			)
			""",
			(
				"Dealers",
				"Warranty",
				"Network Warranty Claim",
				"Claims Awaiting Decision",
				"Network Warranty Claim",
				"Claims Awaiting Decision",
			),
		)
	for doctype in DESK_DOCTYPES:
		if doctype == "Desktop Icon":
			continue
		if frappe.db.exists(doctype, MODULE) and frappe.db.has_column(doctype, "module"):
			if frappe.db.get_value(doctype, MODULE, "module") != MODULE:
				frappe.db.set_value(doctype, MODULE, "module", MODULE, update_modified=False)
