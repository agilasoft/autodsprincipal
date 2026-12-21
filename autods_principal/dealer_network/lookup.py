# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Site lookups used by controllers. Rules stay free of Frappe."""

import frappe

from autods_principal.rules import appointment_covers


def dealer_row(name):
	if not name or not frappe.db.exists("Network Dealer", name):
		return None
	return frappe.get_doc("Network Dealer", name)


def appointment_covers_date(dealer, make, on_date):
	if not dealer or not make:
		return False
	rows = frappe.get_all(
		"Dealer Make Appointment",
		filters={"dealer": dealer, "make": make},
		fields=["start_date", "end_date"],
	)
	return any(appointment_covers(row.start_date, row.end_date, on_date) for row in rows)


def delivery_duplicate(make, chassis, current_name):
	if not make or not chassis:
		return False
	filters = {"make": make, "chassis": chassis, "docstatus": ["<", 2]}
	if current_name:
		filters["name"] = ["!=", current_name]
	return bool(frappe.db.exists("Retail Delivery Report", filters))


def accepted_delivery(dealer, chassis):
	if not dealer or not chassis:
		return False
	return bool(
		frappe.db.exists(
			"Retail Delivery Report",
			{"dealer": dealer, "chassis": chassis, "docstatus": 1},
		)
	)
