# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Import one Intake Batch file into draft facts or exception rows."""

import csv
import io

import frappe
from frappe import _

from autods_principal.dealer_mgt.lookup import (
	accepted_delivery,
	appointment_covers_date,
	dealer_row,
	delivery_duplicate,
)
from autods_principal.rules import (
	PrincipalError,
	clean,
	evaluate_claim,
	evaluate_delivery,
	inspect_import_dealers,
	inspect_import_headers,
)


def import_batch(batch):
	if not batch.import_file:
		frappe.throw(_("Attach an import file."))
	_check_import_role(batch.batch_kind)
	content = _read_file(batch.import_file)
	reader = csv.DictReader(io.StringIO(content))
	if not reader.fieldnames:
		frappe.throw(_("The file has no header row."))
	try:
		inspect_import_headers(reader.fieldnames)
		rows = list(reader)
		inspect_import_dealers([row.get("dealer_code") or row.get("dealer") for row in rows], batch.dealer)
	except PrincipalError as exc:
		frappe.throw(_(str(exc)))

	batch.exceptions = []
	accepted = 0
	for index, row in enumerate(rows, start=2):
		try:
			_accept_row(batch, row)
			accepted += 1
		except PrincipalError as exc:
			batch.append(
				"exceptions",
				{
					"row_number": index,
					"reason": str(exc),
					"raw_line": ",".join(clean(value) for value in row.values()),
				},
			)
	batch.row_count = len(rows)
	batch.accepted_count = accepted
	batch.rejected_count = len(batch.exceptions)
	batch.save()


def _accept_row(batch, row):
	dealer = dealer_row(batch.dealer)
	if batch.batch_kind == "Retail Delivery":
		make = clean(row.get("make_code") or row.get("make"))
		chassis = clean(row.get("chassis"))
		delivery_date = clean(row.get("delivery_date"))
		evaluate_delivery(
			dealer=batch.dealer,
			dealer_found=bool(dealer),
			dealer_status=dealer.status if dealer else "",
			make=make,
			make_found=bool(make) and bool(frappe.db.exists("Make", make)),
			appointed=appointment_covers_date(batch.dealer, make, delivery_date),
			chassis=chassis,
			delivery_date=delivery_date,
			source="File",
			duplicate=delivery_duplicate(make, chassis, None),
			status="Draft",
			docstatus=0,
			submitting=False,
		)
		doc = frappe.get_doc(
			{
				"doctype": "Retail Delivery Report",
				"naming_series": "RDR-.YYYY.-",
				"dealer": batch.dealer,
				"make": make,
				"chassis": chassis,
				"delivery_date": delivery_date,
				"source": "File",
				"dealer_document_reference": clean(row.get("dealer_document_reference")),
			}
		)
		doc.insert()
		return

	chassis = clean(row.get("chassis"))
	failure_date = clean(row.get("failure_date"))
	odometer = row.get("odometer")
	if clean(odometer) != "":
		try:
			odometer = int(odometer)
		except ValueError as exc:
			raise PrincipalError("Odometer must be a whole number of zero or more.") from exc
	else:
		odometer = None
	try:
		evaluate_claim(
			dealer=batch.dealer,
			dealer_found=bool(dealer),
			dealer_status=dealer.status if dealer else "",
			participation=dealer.participation if dealer else "",
			chassis=chassis,
			failure_date=failure_date,
			odometer=odometer,
			decision="",
			accepted_delivery=accepted_delivery(batch.dealer, chassis),
			status="Draft",
			docstatus=0,
			submitting=False,
		)
	except PrincipalError as exc:
		if dealer and dealer.participation == "On AutoDS" and "accepted retail delivery" in str(exc):
			raise PrincipalError("On AutoDS claim has no accepted retail delivery.") from exc
		raise
	doc = frappe.get_doc(
		{
			"doctype": "Network Warranty Claim",
			"naming_series": "NWC-.YYYY.-",
			"dealer": batch.dealer,
			"chassis": chassis,
			"failure_date": failure_date,
			"odometer": odometer,
			"coverage": clean(row.get("coverage")),
			"campaign": clean(row.get("campaign")),
			"failed_part_return": 1 if clean(row.get("failed_part_return")) in ("1", "Yes", "yes") else 0,
			"source": "File",
			"dealer_document_reference": clean(row.get("dealer_document_reference")),
		}
	)
	doc.insert()


def _check_import_role(batch_kind):
	roles = set(frappe.get_roles())
	if "System Manager" in roles:
		return
	if batch_kind == "Retail Delivery" and "Principal Network Manager" in roles:
		return
	if batch_kind == "Warranty Claim" and "Principal Warranty" in roles:
		return
	frappe.throw(_("This role cannot import that batch kind."))


def _read_file(file_url):
	file_name = frappe.db.get_value("File", {"file_url": file_url}, "name")
	if not file_name:
		frappe.throw(_("Import file was not found."))
	content = frappe.get_doc("File", file_name).get_content()
	if isinstance(content, bytes):
		return content.decode("utf-8")
	return content
