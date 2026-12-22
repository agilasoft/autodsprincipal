# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import frappe
from frappe import _


def execute(filters=None):
	columns = [
		{
			"fieldname": "name",
			"label": _("Report"),
			"fieldtype": "Link",
			"options": "Retail Delivery Report",
			"width": 160,
		},
		{
			"fieldname": "dealer",
			"label": _("Dealer"),
			"fieldtype": "Link",
			"options": "Network Dealer",
			"width": 140,
		},
		{"fieldname": "make", "label": _("Make"), "fieldtype": "Link", "options": "Make", "width": 120},
		{"fieldname": "chassis", "label": _("Chassis"), "fieldtype": "Data", "width": 160},
		{"fieldname": "delivery_date", "label": _("Delivery Date"), "fieldtype": "Date", "width": 120},
		{"fieldname": "source", "label": _("Source"), "fieldtype": "Data", "width": 100},
	]
	data = frappe.get_all(
		"Retail Delivery Report",
		filters={"docstatus": 1},
		fields=["name", "dealer", "make", "chassis", "delivery_date", "source"],
		order_by="delivery_date desc",
	)
	return columns, data
