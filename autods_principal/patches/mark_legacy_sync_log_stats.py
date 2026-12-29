# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Mark historical Dealer Sync Log rows so unknown counters are not shown as zeros."""

import frappe


def execute():
	if not frappe.db.exists("DocType", "Dealer Sync Log"):
		return
	if not frappe.db.has_column("Dealer Sync Log", "structured_result"):
		return
	frappe.db.sql(
		"""
		UPDATE `tabDealer Sync Log`
		SET structured_result = 0,
			stats_available = 0
		WHERE IFNULL(execution_id, '') = ''
		"""
	)
