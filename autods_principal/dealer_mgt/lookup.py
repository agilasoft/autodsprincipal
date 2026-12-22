# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Site lookups used by controllers. Rules stay free of Frappe."""

import frappe

from autods_principal.rules import appointment_covers, appointment_is_duplicate


def dealer_row(name):
	if not name or not frappe.db.exists("Network Dealer", name):
		return None
	return frappe.get_doc("Network Dealer", name)


def appointment_duplicate(dealer, make, current_name, is_new):
	if not dealer or not make:
		return False
	existing = frappe.db.get_value(
		"Dealer Make Appointment",
		{"dealer": dealer, "make": make},
		"name",
	)
	return appointment_is_duplicate(
		existing_name=existing,
		current_name=current_name,
		is_new=is_new,
	)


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


def existing_autods_delivery(dealer, reference):
	if not dealer or not reference:
		return None
	return frappe.db.get_value(
		"Retail Delivery Report",
		{"dealer": dealer, "dealer_document_reference": reference, "docstatus": ["<", 2]},
		"name",
	)


def existing_autods_claim(dealer, reference):
	if not dealer or not reference:
		return None
	return frappe.db.get_value(
		"Network Warranty Claim",
		{"dealer": dealer, "dealer_document_reference": reference, "docstatus": ["<", 2]},
		"name",
	)
