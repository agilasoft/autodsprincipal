# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Rename this app's Principal Settings so it does not replace the dealer DocType."""

import frappe

OLD = "Principal Settings"
NEW = "Dealer Mgt Settings"
OWN_MODULE = "Dealer Mgt"


def execute():
	if not frappe.db.exists("DocType", OLD):
		return
	if frappe.db.get_value("DocType", OLD, "module") != OWN_MODULE:
		return
	if frappe.db.exists("DocType", NEW):
		return
	frappe.rename_doc("DocType", OLD, NEW, force=True)
