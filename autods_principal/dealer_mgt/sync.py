# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Hourly pull of enabled Dealer Connection rows whose last Connect succeeded."""

import frappe


def pull_enabled_connections():
	if not frappe.db.exists("DocType", "Dealer Connection"):
		return
	names = frappe.get_all(
		"Dealer Connection",
		filters={"enabled": 1, "last_connect_ok": 1},
		pluck="name",
	)
	for name in names:
		doc = frappe.get_doc("Dealer Connection", name)
		try:
			doc.pull_export()
		except Exception:
			frappe.log_error(title="Dealer Connection pull failed")
