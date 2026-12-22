# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import frappe
from frappe import _


def execute(filters=None):
	columns = [
		{
			"fieldname": "name",
			"label": _("Claim"),
			"fieldtype": "Link",
			"options": "Network Warranty Claim",
			"width": 160,
		},
		{
			"fieldname": "dealer",
			"label": _("Dealer"),
			"fieldtype": "Link",
			"options": "Network Dealer",
			"width": 140,
		},
		{"fieldname": "chassis", "label": _("Chassis"), "fieldtype": "Data", "width": 160},
		{"fieldname": "failure_date", "label": _("Failure Date"), "fieldtype": "Date", "width": 120},
		{"fieldname": "decision", "label": _("Decision"), "fieldtype": "Data", "width": 120},
	]
	data = frappe.get_all(
		"Network Warranty Claim",
		filters={"docstatus": 1, "decision": ["in", ["", None]]},
		fields=["name", "dealer", "chassis", "failure_date", "decision"],
		order_by="failure_date desc",
	)
	return columns, data
