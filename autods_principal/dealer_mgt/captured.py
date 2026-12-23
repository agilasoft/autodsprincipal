# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Queue of captured draft facts. Dealers submits deliveries. Support submits claims."""

import frappe
from frappe import _

from autods_principal.dealer_mgt.lookup import accepted_delivery
from autods_principal.permissions import STAFF_ROLES
from autods_principal.rules import PrincipalError, clean

DELIVERY = "Retail Delivery Report"
CLAIM = "Network Warranty Claim"
DELIVERY_SUBMIT_ROLES = {"System Manager", "Principal Network Manager"}
CLAIM_SUBMIT_ROLES = {"System Manager", "Principal Warranty"}


def _require_staff():
	if frappe.session.user == "Administrator":
		return
	if STAFF_ROLES.intersection(frappe.get_roles()):
		return
	frappe.throw(_("This role cannot open captured drafts."))


def _can_submit_delivery():
	if frappe.session.user == "Administrator":
		return True
	return bool(DELIVERY_SUBMIT_ROLES.intersection(frappe.get_roles()))


def _can_submit_claim():
	if frappe.session.user == "Administrator":
		return True
	return bool(CLAIM_SUBMIT_ROLES.intersection(frappe.get_roles()))


@frappe.whitelist()
def list_captured_drafts():
	_require_staff()
	rows = []
	for doc in frappe.get_all(
		DELIVERY,
		filters={"docstatus": 0},
		fields=["name", "dealer", "chassis", "make", "delivery_date", "source"],
		order_by="modified desc",
	):
		rows.append(
			{
				"fact": "Retail Delivery",
				"doctype": DELIVERY,
				"name": doc.name,
				"dealer": doc.dealer,
				"chassis": doc.chassis,
				"make": doc.make,
				"fact_date": str(doc.delivery_date or ""),
				"source": doc.source,
				"delivery": "Draft",
				"can_submit": _can_submit_delivery(),
			}
		)
	for doc in frappe.get_all(
		CLAIM,
		filters={"docstatus": 0},
		fields=["name", "dealer", "chassis", "failure_date", "source"],
		order_by="modified desc",
	):
		if accepted_delivery(doc.dealer, doc.chassis):
			delivery_state = "Submitted"
		elif frappe.db.exists(
			DELIVERY,
			{"dealer": doc.dealer, "chassis": doc.chassis, "docstatus": 0},
		):
			delivery_state = "Draft"
		else:
			delivery_state = "Missing"
		rows.append(
			{
				"fact": "Warranty Claim",
				"doctype": CLAIM,
				"name": doc.name,
				"dealer": doc.dealer,
				"chassis": doc.chassis,
				"make": "",
				"fact_date": str(doc.failure_date or ""),
				"source": doc.source,
				"delivery": delivery_state,
				"can_submit": _can_submit_claim() and delivery_state == "Submitted",
			}
		)
	return rows


@frappe.whitelist()
def submit_captured_draft(doctype, name):
	_require_staff()
	kind = clean(doctype)
	docname = clean(name)
	if kind == DELIVERY:
		if not _can_submit_delivery():
			frappe.throw(_("This role cannot submit a retail delivery."))
	elif kind == CLAIM:
		if not _can_submit_claim():
			frappe.throw(_("This role cannot submit a warranty claim."))
	else:
		frappe.throw(_("Captured drafts are retail deliveries and warranty claims."))
	if not docname or not frappe.db.exists(kind, docname):
		frappe.throw(_("The captured draft was not found."))
	doc = frappe.get_doc(kind, docname)
	doc.check_permission("submit")
	if doc.docstatus != 0:
		frappe.throw(_("This fact is already submitted."))
	if kind == CLAIM and not accepted_delivery(doc.dealer, doc.chassis):
		raise_claim_needs_delivery()
	doc.submit()
	return {"doctype": kind, "name": doc.name, "status": doc.status}


def raise_claim_needs_delivery():
	frappe.throw(_("Submit the retail delivery for this chassis before submitting the claim."))


@frappe.whitelist()
def submit_captured_drafts(rows=None):
	"""Submit selected drafts. Deliveries go first so a matching claim can follow."""
	_require_staff()
	items = frappe.parse_json(rows) if isinstance(rows, str) else (rows or [])
	deliveries = [row for row in items if clean(row.get("doctype")) == DELIVERY]
	claims = [row for row in items if clean(row.get("doctype")) == CLAIM]
	results = []
	for row in deliveries + claims:
		try:
			results.append(submit_captured_draft(row.get("doctype"), row.get("name")))
		except (PrincipalError, frappe.ValidationError) as exc:
			results.append(
				{
					"doctype": clean(row.get("doctype")),
					"name": clean(row.get("name")),
					"error": str(exc),
				}
			)
	return results
