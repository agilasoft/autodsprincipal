# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Apply one AutoDS export payload into draft Dealer Mgt facts."""

import json

import frappe
from frappe import _

from autods_principal.autods_contract import (
	CLAIM_DOCTYPE,
	DELIVERY_DOCTYPE,
	inspect_export_payload,
	map_claim,
	map_delivery,
	normalize_source_docstatus,
	require_autods_dealer,
)
from autods_principal.dealer_mgt.lookup import (
	appointment_covers_date,
	appointment_exists,
	captured_delivery,
	dealer_row,
	delivery_duplicate,
	existing_autods_claim,
	existing_autods_delivery,
)
from autods_principal.dealer_mgt.sync_result import (
	MISSING_DELIVERY_MESSAGE,
	REASON_ALREADY_IMPORTED,
	REASON_ALREADY_REPORTED,
	REASON_APPOINTMENT_DATE_NOT_COVERED,
	REASON_CREATED,
	REASON_MISSING_DELIVERY_DEPENDENCY,
	REASON_MISSING_DEALER_APPOINTMENT,
	REASON_SOURCE_CANCELLED,
	REASON_UNEXPECTED_IMPORT_ERROR,
	REASON_UNKNOWN_SOURCE_CANCELLATION,
	ImportInterrupted,
	build_import_result,
	reason_code_for,
	row_result,
)
from autods_principal.rules import (
	PrincipalError,
	clean,
	evaluate_claim,
	evaluate_delivery,
)

RECEIVE_ROLES = (
	"System Manager",
	"Principal Administrator",
	"Principal Network Manager",
	"Principal Warranty",
)


def apply_export(export):
	if not export.payload_file:
		frappe.throw(_("Attach an AutoDS export file."))
	_check_apply_role()
	from autods_principal.dealer_mgt.import_run import run_logged_import
	from autods_principal.dealer_mgt.sync_log import persist_import_failure
	from autods_principal.dealer_mgt.sync_result import new_execution_id, reason_code_for

	execution_id = new_execution_id()
	try:
		payload = _read_payload(export.payload_file)
		result = run_logged_import(
			dealer=export.dealer,
			payload=payload,
			direction="In",
			document_type="AutoDS Export",
			local_name=export.name,
			trigger_type="File Import",
			allow_empty=False,
			idempotent=False,
			commit_on_failure=False,
			execution_id=execution_id,
		)
	except PrincipalError as exc:
		frappe.throw(_(str(exc)))
	except ImportInterrupted as exc:
		frappe.throw(_(str(exc)))
	except Exception as exc:
		persist_import_failure(
			direction="In",
			dealer=export.dealer,
			document_type="AutoDS Export",
			local_name=export.name,
			message=str(exc),
			execution_id=execution_id,
			trigger_type="File Import",
			reason_code=reason_code_for(exc),
		)
		frappe.throw(_(str(exc)))
	export.exceptions = []
	for item in result["exceptions"]:
		export.append(
			"exceptions",
			{
				"row_number": item.get("row_number"),
				"reason": item.get("reason"),
				"raw_line": item.get("raw_line"),
			},
		)
	export.row_count = result["row_count"]
	export.accepted_count = result["accepted"]
	export.rejected_count = result["rejected"]
	export.site_identifier = result["site_identifier"]
	export.save()
	return result


def apply_rows(
	dealer_name,
	payload,
	*,
	allow_empty=False,
	idempotent=True,
	execution_id="",
	trigger_type="",
):
	dealer = dealer_row(dealer_name)
	if not dealer:
		raise PrincipalError("Dealer was not found.")
	require_autods_dealer(participation=dealer.participation, site_identifier=dealer.site_identifier)
	inspected = inspect_export_payload(
		payload,
		dealer_site=dealer.site_identifier,
		allow_empty=allow_empty,
	)
	results = []
	rows = [("delivery", row) for row in inspected["deliveries"]] + [
		("claim", row) for row in inspected["claims"]
	]
	for index, (kind, row) in enumerate(rows, start=1):
		source_doctype = DELIVERY_DOCTYPE if kind == "delivery" else CLAIM_DOCTYPE
		source_reference = clean(row.get("name"))
		source_docstatus = _row_source_docstatus(row)
		try:
			if kind == "delivery":
				outcome = _accept_delivery(dealer_name, dealer, row, idempotent=idempotent)
			else:
				outcome = _accept_claim(dealer_name, dealer, row, idempotent=idempotent)
			outcome["row_number"] = index
			outcome["source_doctype"] = source_doctype
			outcome["source_reference"] = source_reference
			results.append(_stamp_source_docstatus(outcome, source_docstatus))
		except PrincipalError as exc:
			message = str(exc)
			reason = reason_code_for(exc, default=REASON_UNEXPECTED_IMPORT_ERROR)
			if reason == REASON_MISSING_DEALER_APPOINTMENT and kind == "delivery":
				mapped_make = clean(row.get("make"))
				if appointment_exists(dealer_name, mapped_make):
					reason = REASON_APPOINTMENT_DATE_NOT_COVERED
			if "accepted retail delivery" in message or message == MISSING_DELIVERY_MESSAGE:
				message = MISSING_DELIVERY_MESSAGE
				reason = REASON_MISSING_DELIVERY_DEPENDENCY
			results.append(
				row_result(
					row_number=index,
					source_doctype=source_doctype,
					source_reference=source_reference,
					operation="rejected",
					reason_code=reason,
					message=message,
					severity="Error",
					source_docstatus=source_docstatus,
				)
			)
		except Exception as exc:
			results.append(
				row_result(
					row_number=index,
					source_doctype=source_doctype,
					source_reference=source_reference,
					operation="unprocessed",
					reason_code=REASON_UNEXPECTED_IMPORT_ERROR,
					message="The import stopped before this row was processed.",
					severity="Error",
					source_docstatus=source_docstatus,
				)
			)
			for later_index, (later_kind, later_row) in enumerate(rows[index:], start=index + 1):
				results.append(
					row_result(
						row_number=later_index,
						source_doctype=DELIVERY_DOCTYPE if later_kind == "delivery" else CLAIM_DOCTYPE,
						source_reference=clean(later_row.get("name")),
						operation="unprocessed",
						reason_code=REASON_UNEXPECTED_IMPORT_ERROR,
						message="The import stopped before this row was processed.",
						severity="Error",
						source_docstatus=_row_source_docstatus(later_row),
					)
				)
			partial = build_import_result(
				results=results,
				site_identifier=dealer.site_identifier,
				execution_id=execution_id,
				technical_status="Failed",
				trigger_type=trigger_type,
				dealer=dealer_name,
			)
			raise ImportInterrupted(str(exc), partial) from exc
	return build_import_result(
		results=results,
		site_identifier=dealer.site_identifier,
		execution_id=execution_id,
		technical_status="Complete",
		trigger_type=trigger_type,
		dealer=dealer_name,
	)


def _accept_delivery(dealer_name, dealer, row, *, idempotent):
	mapped = map_delivery(row)
	existing = existing_autods_delivery(dealer_name, mapped["dealer_document_reference"])
	if mapped["cancelled"]:
		if not existing:
			raise PrincipalError(
				"Cancelled AutoDS delivery has no principal report.",
				reason_code=REASON_UNKNOWN_SOURCE_CANCELLATION,
			)
		cancelled = _cancel_or_drop("Retail Delivery Report", existing)
		cancelled["source_doctype"] = DELIVERY_DOCTYPE
		cancelled["source_reference"] = mapped["dealer_document_reference"]
		return cancelled
	if existing:
		if idempotent:
			return row_result(
				row_number=0,
				source_doctype=DELIVERY_DOCTYPE,
				source_reference=mapped["dealer_document_reference"],
				target_doctype="Retail Delivery Report",
				target_document=existing,
				operation="skipped",
				reason_code=REASON_ALREADY_IMPORTED,
				message="Retail delivery report already imported.",
			)
		raise PrincipalError(
			"This AutoDS delivery is already reported.",
			reason_code=REASON_ALREADY_REPORTED,
		)
	appointed = appointment_covers_date(dealer_name, mapped["make"], mapped["delivery_date"])
	evaluate_delivery(
		dealer=dealer_name,
		dealer_found=True,
		dealer_status=dealer.status,
		make=mapped["make"],
		make_found=bool(mapped["make"]) and bool(frappe.db.exists("Make", mapped["make"])),
		appointed=appointed,
		chassis=mapped["chassis"],
		delivery_date=mapped["delivery_date"],
		source="AutoDS",
		duplicate=delivery_duplicate(mapped["make"], mapped["chassis"], None),
		status="Draft",
		docstatus=0,
		submitting=False,
	)
	doc = frappe.get_doc(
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
	)
	doc.insert()
	return row_result(
		row_number=0,
		source_doctype=DELIVERY_DOCTYPE,
		source_reference=mapped["dealer_document_reference"],
		target_doctype="Retail Delivery Report",
		target_document=doc.name,
		operation="created",
		reason_code=REASON_CREATED,
		message="Retail delivery report created.",
	)


def _accept_claim(dealer_name, dealer, row, *, idempotent):
	mapped = map_claim(row)
	existing = existing_autods_claim(dealer_name, mapped["dealer_document_reference"])
	if mapped["cancelled"]:
		if not existing:
			raise PrincipalError(
				"Cancelled AutoDS claim has no principal claim.",
				reason_code=REASON_UNKNOWN_SOURCE_CANCELLATION,
			)
		cancelled = _cancel_or_drop("Network Warranty Claim", existing)
		cancelled["source_doctype"] = CLAIM_DOCTYPE
		cancelled["source_reference"] = mapped["dealer_document_reference"]
		return cancelled
	if existing:
		if idempotent:
			return row_result(
				row_number=0,
				source_doctype=CLAIM_DOCTYPE,
				source_reference=mapped["dealer_document_reference"],
				target_doctype="Network Warranty Claim",
				target_document=existing,
				operation="skipped",
				reason_code=REASON_ALREADY_IMPORTED,
				message="Network warranty claim already imported.",
			)
		raise PrincipalError(
			"This AutoDS claim is already reported.",
			reason_code=REASON_ALREADY_REPORTED,
		)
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
			accepted_delivery=captured_delivery(dealer_name, mapped["chassis"]),
			status="Draft",
			docstatus=0,
			submitting=False,
		)
	except PrincipalError as exc:
		if "accepted retail delivery" in str(exc):
			raise PrincipalError(
				MISSING_DELIVERY_MESSAGE,
				reason_code=REASON_MISSING_DELIVERY_DEPENDENCY,
			) from exc
		raise
	doc = frappe.get_doc(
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
	)
	doc.insert()
	return row_result(
		row_number=0,
		source_doctype=CLAIM_DOCTYPE,
		source_reference=mapped["dealer_document_reference"],
		target_doctype="Network Warranty Claim",
		target_document=doc.name,
		operation="created",
		reason_code=REASON_CREATED,
		message="Network warranty claim created.",
		dependency_reference=mapped["chassis"],
	)


def _row_source_docstatus(row):
	if not isinstance(row, dict):
		return None
	return normalize_source_docstatus(row.get("docstatus"))


def _stamp_source_docstatus(outcome, source_docstatus):
	stamped = dict(outcome or {})
	stamped["source_docstatus"] = source_docstatus
	stamped["source_docstatus_known"] = 0 if source_docstatus is None else 1
	return stamped


def _cancel_or_drop(doctype, name):
	doc = frappe.get_doc(doctype, name)
	if doc.docstatus == 1:
		doc.cancel()
		return row_result(
			row_number=0,
			source_doctype="",
			source_reference="",
			target_doctype=doctype,
			target_document=name,
			operation="cancelled",
			reason_code=REASON_SOURCE_CANCELLED,
			message="Principal document cancelled from the source cancellation.",
			previous_target_document=name,
		)
	if doc.docstatus == 0:
		frappe.delete_doc(doctype, name)
		return row_result(
			row_number=0,
			source_doctype="",
			source_reference="",
			target_doctype=doctype,
			target_document="",
			operation="cancelled",
			reason_code=REASON_SOURCE_CANCELLED,
			message="Draft principal document deleted from the source cancellation.",
			previous_target_document=name,
		)
	return row_result(
		row_number=0,
		source_doctype="",
		source_reference="",
		target_doctype=doctype,
		target_document=name,
		operation="skipped",
		reason_code=REASON_ALREADY_IMPORTED,
		message="The principal document was already cancelled.",
		previous_target_document=name,
	)


def _check_apply_role():
	roles = set(frappe.get_roles())
	if roles.intersection(set(RECEIVE_ROLES)):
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
