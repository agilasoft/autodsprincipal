# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Apply one AutoDS Export payload into draft Dealer Mgt facts."""

import json

import frappe
from frappe import _

from autods_principal.autods_contract import (
	inspect_export_payload,
	map_claim,
	map_delivery,
	require_autods_dealer,
)
from autods_principal.dealer_mgt.lookup import (
	accepted_delivery,
	appointment_covers_date,
	dealer_row,
	delivery_duplicate,
	existing_autods_claim,
	existing_autods_delivery,
)
from autods_principal.rules import (
	PrincipalError,
	clean,
	evaluate_claim,
	evaluate_delivery,
)


def apply_export(export):
	if not export.payload_file:
		frappe.throw(_("Attach an AutoDS export file."))
	_check_apply_role()
	dealer = dealer_row(export.dealer)
	if not dealer:
		frappe.throw(_("Dealer was not found."))
	try:
		require_autods_dealer(participation=dealer.participation, site_identifier=dealer.site_identifier)
		payload = inspect_export_payload(
			_read_payload(export.payload_file), dealer_site=dealer.site_identifier
		)
	except PrincipalError as exc:
		frappe.throw(_(str(exc)))

	export.exceptions = []
	accepted = 0
	rows = [("delivery", row) for row in payload["deliveries"]] + [
		("claim", row) for row in payload["claims"]
	]
	for index, (kind, row) in enumerate(rows, start=1):
		try:
			if kind == "delivery":
				_accept_delivery(export.dealer, dealer, row)
			else:
				_accept_claim(export.dealer, dealer, row)
			accepted += 1
		except PrincipalError as exc:
			export.append(
				"exceptions",
				{
					"row_number": index,
					"reason": str(exc),
					"raw_line": clean(row.get("name")),
				},
			)
	export.row_count = len(rows)
	export.accepted_count = accepted
	export.rejected_count = len(export.exceptions)
	export.site_identifier = dealer.site_identifier
	export.save()


def _accept_delivery(dealer_name, dealer, row):
	mapped = map_delivery(row)
	existing = existing_autods_delivery(dealer_name, mapped["dealer_document_reference"])
	if mapped["cancelled"]:
		if not existing:
			raise PrincipalError("Cancelled AutoDS delivery has no principal report.")
		doc = frappe.get_doc("Retail Delivery Report", existing)
		if doc.docstatus == 1:
			doc.cancel()
		return
	if existing:
		raise PrincipalError("This AutoDS delivery is already reported.")
	evaluate_delivery(
		dealer=dealer_name,
		dealer_found=True,
		dealer_status=dealer.status,
		make=mapped["make"],
		make_found=bool(mapped["make"]) and bool(frappe.db.exists("Make", mapped["make"])),
		appointed=appointment_covers_date(dealer_name, mapped["make"], mapped["delivery_date"]),
		chassis=mapped["chassis"],
		delivery_date=mapped["delivery_date"],
		source="AutoDS",
		duplicate=delivery_duplicate(mapped["make"], mapped["chassis"], None),
		status="Draft",
		docstatus=0,
		submitting=False,
	)
	frappe.get_doc(
		{
			"doctype": "Retail Delivery Report",
			"naming_series": "RDR-.YYYY.-",
			"dealer": dealer_name,
			"make": mapped["make"],
			"chassis": mapped["chassis"],
			"delivery_date": mapped["delivery_date"],
			"source": "AutoDS",
			"dealer_document_reference": mapped["dealer_document_reference"],
		}
	).insert()


def _accept_claim(dealer_name, dealer, row):
	mapped = map_claim(row)
	existing = existing_autods_claim(dealer_name, mapped["dealer_document_reference"])
	if mapped["cancelled"]:
		if not existing:
			raise PrincipalError("Cancelled AutoDS claim has no principal claim.")
		doc = frappe.get_doc("Network Warranty Claim", existing)
		if doc.docstatus == 1:
			doc.cancel()
		return
	if existing:
		raise PrincipalError("This AutoDS claim is already reported.")
	try:
		evaluate_claim(
			dealer=dealer_name,
			dealer_found=True,
			dealer_status=dealer.status,
			participation=dealer.participation,
			chassis=mapped["chassis"],
			failure_date=mapped["failure_date"],
			odometer=mapped["odometer"],
			decision="",
			accepted_delivery=accepted_delivery(dealer_name, mapped["chassis"]),
			status="Draft",
			docstatus=0,
			submitting=False,
		)
	except PrincipalError as exc:
		if "accepted retail delivery" in str(exc):
			raise PrincipalError("On AutoDS claim has no accepted retail delivery.") from exc
		raise
	frappe.get_doc(
		{
			"doctype": "Network Warranty Claim",
			"naming_series": "NWC-.YYYY.-",
			"dealer": dealer_name,
			"chassis": mapped["chassis"],
			"failure_date": mapped["failure_date"],
			"odometer": mapped["odometer"],
			"coverage": mapped["coverage"],
			"campaign": mapped["campaign"],
			"failed_part_return": mapped["failed_part_return"],
			"source": "AutoDS",
			"dealer_document_reference": mapped["dealer_document_reference"],
		}
	).insert()


def _check_apply_role():
	roles = set(frappe.get_roles())
	if roles.intersection(
		{"System Manager", "Principal Administrator", "Principal Network Manager", "Principal Warranty"}
	):
		return
	frappe.throw(_("This role cannot apply an AutoDS export."))


def _read_payload(file_url):
	file_name = frappe.db.get_value("File", {"file_url": file_url}, "name")
	if not file_name:
		frappe.throw(_("AutoDS export file was not found."))
	content = frappe.get_doc("File", file_name).get_content()
	if isinstance(content, bytes):
		content = content.decode("utf-8")
	try:
		return json.loads(content)
	except json.JSONDecodeError as exc:
		frappe.throw(_("The AutoDS export file is not valid JSON."))
		raise exc
