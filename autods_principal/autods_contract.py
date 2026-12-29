# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""AutoDS export contract. This module does not import Frappe.

A dealer AutoDS site may publish submitted Vehicle Delivery Note and Warranty
Claim snapshots. The principal Dealer Mgt module accepts only the fields named
here. Customer contact, plate, cost, and ledger lines stay on the dealer site.
"""

from autods_principal.rules import BLOCKED_COLUMNS, PrincipalError, clean

DELIVERY_DOCTYPE = "Vehicle Delivery Note"
CLAIM_DOCTYPE = "Warranty Claim"

DELIVERY_FIELDS = (
	"name",
	"docstatus",
	"posting_date",
	"chassis_number",
	"vehicle_unit",
	"make",
)
CLAIM_FIELDS = (
	"name",
	"docstatus",
	"repair_order",
	"vehicle_unit",
	"vehicle_chassis_number",
	"failure_date",
	"odometer",
	"coverage",
	"campaign",
	"failed_part_return",
)
BLOCKED_EXPORT_FIELDS = BLOCKED_COLUMNS | {
	"customer",
	"customer_name",
	"contact_mobile",
	"contact_email",
	"contact_person",
	"customer_address",
	"address_display",
	"shipping_address",
	"plate_no",
	"grand_total",
	"net_total",
	"base_price",
	"discount_amount",
	"purchase_price",
	"current_cost",
	"sales_invoice",
	"journal_entry",
	"vehicle_cost_ledger",
	"vehicle_inventory_account",
	"cogs_account",
}


def normalize_source_docstatus(value):
	"""Return 0, 1, or 2 from a source document status, or None if unknown.

	Rejects bool. Accepts int 0/1/2 and stripped strings "0"/"1"/"2".
	Does not truncate other numeric values into a valid status.
	"""
	if isinstance(value, bool) or value is None:
		return None
	if isinstance(value, int):
		return value if value in (0, 1, 2) else None
	if isinstance(value, str):
		text = value.strip()
		if text in ("0", "1", "2"):
			return int(text)
	return None


def inspect_export_header(payload, *, dealer_site, allow_empty=False):
	"""Validate the export envelope. Row inspection stays in inspect_export_payload."""
	if not isinstance(payload, dict):
		raise PrincipalError("The AutoDS export must be a JSON object.")
	site = clean(payload.get("site_identifier"))
	expected = clean(dealer_site)
	if not expected:
		raise PrincipalError("An On AutoDS dealer needs a site identifier.")
	if site != expected:
		raise PrincipalError("The export site identifier does not match this dealer.")
	deliveries = payload.get("deliveries") or []
	claims = payload.get("claims") or []
	if not isinstance(deliveries, list) or not isinstance(claims, list):
		raise PrincipalError("Deliveries and claims must be lists.")
	if not deliveries and not claims and not allow_empty:
		raise PrincipalError("The AutoDS export has no deliveries or claims.")
	return {"site_identifier": site, "deliveries": deliveries, "claims": claims}


def inspect_delivery_row(row):
	_inspect_row(row, DELIVERY_FIELDS, DELIVERY_DOCTYPE)


def inspect_claim_row(row):
	_inspect_row(row, CLAIM_FIELDS, CLAIM_DOCTYPE)


def inspect_export_payload(payload, *, dealer_site, allow_empty=False):
	inspected = inspect_export_header(payload, dealer_site=dealer_site, allow_empty=allow_empty)
	for row in inspected["deliveries"]:
		inspect_delivery_row(row)
	for row in inspected["claims"]:
		inspect_claim_row(row)
	return inspected


def map_delivery(row):
	_require_submitted_or_cancelled(row, DELIVERY_DOCTYPE)
	chassis = clean(row.get("chassis_number") or row.get("vehicle_unit"))
	make = clean(row.get("make"))
	delivery_date = _as_day(row.get("posting_date"))
	return {
		"kind": "delivery",
		"cancelled": _docstatus(row) == 2,
		"dealer_document_reference": clean(row.get("name")),
		"chassis": chassis,
		"make": make,
		"delivery_date": delivery_date,
		"source": "AutoDS",
	}


def map_claim(row):
	_require_submitted_or_cancelled(row, CLAIM_DOCTYPE)
	chassis = clean(row.get("vehicle_chassis_number") or row.get("vehicle_unit"))
	return {
		"kind": "claim",
		"cancelled": _docstatus(row) == 2,
		"dealer_document_reference": clean(row.get("name")),
		"chassis": chassis,
		"failure_date": _as_day(row.get("failure_date")),
		"odometer": _as_odometer(row.get("odometer")),
		"coverage": clean(row.get("coverage")),
		"campaign": clean(row.get("campaign")),
		"failed_part_return": 1 if row.get("failed_part_return") in (1, "1", True, "Yes", "yes") else 0,
		"source": "AutoDS",
	}


def require_autods_dealer(*, participation, site_identifier):
	if clean(participation) != "On AutoDS":
		raise PrincipalError("An AutoDS export is accepted only for an On AutoDS dealer.")
	if not clean(site_identifier):
		raise PrincipalError("An On AutoDS dealer needs a site identifier.")


def _inspect_row(row, allowed, doctype):
	if not isinstance(row, dict):
		raise PrincipalError(doctype + " export rows must be objects.")
	keys = [clean(key).lower() for key in row]
	blocked = [key for key in keys if key in BLOCKED_EXPORT_FIELDS]
	if blocked:
		raise PrincipalError(
			"The AutoDS export contains a field this module does not accept: " + ", ".join(blocked) + "."
		)
	unknown = [clean(key) for key in row if clean(key).lower() not in allowed]
	if unknown:
		raise PrincipalError(
			"The AutoDS export contains a field outside the contract: " + ", ".join(unknown) + "."
		)
	if not clean(row.get("name")):
		raise PrincipalError(doctype + " export rows need the dealer document name.")


def _require_submitted_or_cancelled(row, doctype):
	status = _docstatus(row)
	if status == 0:
		raise PrincipalError("Only a submitted " + doctype + " is a network fact.")
	if status not in (1, 2):
		raise PrincipalError(doctype + " docstatus must be 1 or 2.")


def _docstatus(row):
	value = row.get("docstatus")
	if value in (None, ""):
		raise PrincipalError("docstatus is required.")
	try:
		return int(value)
	except (TypeError, ValueError) as exc:
		raise PrincipalError("docstatus must be 0, 1, or 2.") from exc


def _as_day(value):
	text = clean(value)
	if not text:
		return ""
	return text[:10]


def _as_odometer(value):
	if value is None or value == "":
		return None
	if isinstance(value, bool):
		raise PrincipalError("Odometer must be a whole number of zero or more.")
	if isinstance(value, int):
		if value < 0:
			raise PrincipalError("Odometer must be a whole number of zero or more.")
		return value
	text = clean(value)
	if not text.isdigit():
		raise PrincipalError("Odometer must be a whole number of zero or more.")
	return int(text)
