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


def appointment_exists(dealer, make):
	if not dealer or not make:
		return False
	return bool(
		frappe.db.exists(
			"Dealer Make Appointment",
			{"dealer": dealer, "make": make},
		)
	)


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


def captured_delivery(dealer, chassis):
	"""A draft or submitted delivery for this dealer and chassis.

	Capture inserts drafts. An On AutoDS claim draft may follow that captured
	delivery. Submit still requires a submitted delivery.
	"""
	if not dealer or not chassis:
		return False
	return bool(
		frappe.db.exists(
			"Retail Delivery Report",
			{"dealer": dealer, "chassis": chassis, "docstatus": ["<", 2]},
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


def dealer_for_export(*, dealer, site_identifier):
	from autods_principal.autods_contract import require_autods_dealer
	from autods_principal.rules import PrincipalError, clean

	name = clean(dealer)
	site = clean(site_identifier)
	row = dealer_row(name) if name else None
	if not row and site:
		found = frappe.db.get_value("Network Dealer", {"site_identifier": site}, "name")
		row = dealer_row(found) if found else None
	if not row:
		raise PrincipalError("Dealer was not found.")
	require_autods_dealer(participation=row.participation, site_identifier=row.site_identifier)
	if site and clean(row.site_identifier) != site:
		raise PrincipalError("The export site identifier does not match this dealer.")
	if name and clean(row.name) != name and clean(row.dealer_code) != name:
		raise PrincipalError("The export dealer does not match this Network Dealer.")
	return row


def preview_local_snapshot(dealer):
	"""Batch-load permission-visible local rows used by Preview Remote Export.

	Import lookups stay on the existing helpers. This snapshot never writes.
	"""
	row = dealer_row(dealer)
	snapshot = {
		"dealer": dealer,
		"dealer_found": bool(row),
		"dealer_status": row.status if row else "",
		"participation": row.participation if row else "",
		"site_identifier": row.site_identifier if row else "",
		"dealer_code": row.dealer_code if row else dealer,
		"makes": [],
		"makes_readable": _can_read("Make"),
		"appointments": [],
		"appointments_readable": _can_read("Dealer Make Appointment"),
		"deliveries": [],
		"deliveries_readable": _can_read("Retail Delivery Report"),
		"claims": [],
		"claims_readable": _can_read("Network Warranty Claim"),
		"hidden_delivery_refs": [],
		"hidden_claim_refs": [],
		"truncated": False,
	}
	limit = 10000
	if snapshot["makes_readable"]:
		snapshot["makes"] = frappe.get_list("Make", pluck="name", limit_page_length=limit)
		snapshot["truncated"] = snapshot["truncated"] or len(snapshot["makes"]) >= limit
	if snapshot["appointments_readable"] and dealer:
		snapshot["appointments"] = frappe.get_list(
			"Dealer Make Appointment",
			filters={"dealer": dealer},
			fields=["name", "make", "start_date", "end_date"],
			limit_page_length=limit,
		)
		snapshot["truncated"] = snapshot["truncated"] or len(snapshot["appointments"]) >= limit
	if snapshot["deliveries_readable"] and dealer:
		snapshot["deliveries"] = frappe.get_list(
			"Retail Delivery Report",
			filters={"docstatus": ["<", 2]},
			fields=[
				"name",
				"dealer",
				"make",
				"chassis",
				"docstatus",
				"dealer_document_reference",
			],
			limit_page_length=limit,
		)
		snapshot["truncated"] = snapshot["truncated"] or len(snapshot["deliveries"]) >= limit
	if snapshot["claims_readable"] and dealer:
		snapshot["claims"] = frappe.get_list(
			"Network Warranty Claim",
			filters={"dealer": dealer, "docstatus": ["<", 2]},
			fields=["name", "dealer", "chassis", "docstatus", "dealer_document_reference"],
			limit_page_length=limit,
		)
		snapshot["truncated"] = snapshot["truncated"] or len(snapshot["claims"]) >= limit
	return snapshot


def _can_read(doctype):
	try:
		return bool(frappe.has_permission(doctype, "read"))
	except Exception:
		return False


def connection_for_dealer(dealer):
	if not dealer or not frappe.db.exists("DocType", "Dealer Connection"):
		return None
	name = frappe.db.get_value("Dealer Connection", {"dealer": dealer}, "name")
	if not name:
		return None
	return frappe.get_doc("Dealer Connection", name)
