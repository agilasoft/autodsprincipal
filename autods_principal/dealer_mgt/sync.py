# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Hourly pull of enabled Dealer Connection rows whose last Connect succeeded."""

import frappe

from autods_principal.dealer_mgt.sync_result import scheduler_aggregate


def pull_enabled_connections():
	if not frappe.db.exists("DocType", "Dealer Connection"):
		return scheduler_aggregate([])
	names = frappe.get_all(
		"Dealer Connection",
		filters={"enabled": 1, "last_connect_ok": 1},
		pluck="name",
	)
	results = []
	previous_trigger = getattr(frappe.flags, "autods_sync_trigger", "")
	frappe.flags.autods_sync_trigger = "Scheduled Pull"
	try:
		for name in names:
			doc = frappe.get_doc("Dealer Connection", name)
			try:
				result = doc.pull_export() or {}
				result.setdefault("dealer", doc.dealer)
				result.setdefault("connection", name)
				results.append(result)
			except Exception as exc:
				frappe.log_error(title="Dealer Connection pull failed")
				results.append(
					{
						"dealer": doc.dealer,
						"connection": name,
						"outcome": "Failed",
						"technical_status": "Failed",
						"stats_available": 0,
						"message": str(exc),
					}
				)
	finally:
		frappe.flags.autods_sync_trigger = previous_trigger
	summary = scheduler_aggregate(results)
	summary["job"] = "autods_principal.dealer_mgt.sync.pull_enabled_connections"
	return summary
