# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Write a Dealer Sync Log row. Secrets stay out of the message."""

import frappe

from autods_principal.autods_remote import redact_secrets
from autods_principal.dealer_mgt.sync_result import (
	advances_last_successful_sync,
	legacy_outcome,
	summary_message,
)


def write_sync_log(
	*,
	direction,
	dealer,
	document_type,
	local_name,
	outcome,
	message,
	secrets=(),
	execution_id="",
	business_outcome="",
	technical_status="",
	trigger_type="",
	site_identifier="",
	connection="",
	started_at="",
	completed_at="",
	duration=None,
	counters=None,
	results=None,
	structured_result=0,
):
	if not frappe.db.exists("DocType", "Dealer Sync Log"):
		return None
	text = redact_secrets(message, secrets)
	payload = {
		"doctype": "Dealer Sync Log",
		"naming_series": "DSL-.YYYY.-",
		"direction": direction,
		"dealer": dealer or "",
		"document_type": document_type or "",
		"local_name": local_name or "",
		"outcome": outcome,
		"message": text,
	}
	if _has_field("execution_id"):
		payload.update(
			{
				"execution_id": execution_id or "",
				"business_outcome": business_outcome or "",
				"technical_status": technical_status or "",
				"trigger_type": trigger_type or "",
				"site_identifier": site_identifier or "",
				"dealer_connection": connection or "",
				"started_at": started_at or None,
				"completed_at": completed_at or None,
				"duration": duration,
				"structured_result": 1 if structured_result else 0,
			}
		)
		if structured_result and counters:
			payload.update(
				{
					"total_rows": counters.get("total_rows"),
					"created_count": counters.get("created"),
					"updated_count": counters.get("updated"),
					"skipped_count": counters.get("skipped"),
					"cancelled_count": counters.get("cancelled"),
					"rejected_count": counters.get("rejected"),
					"conflict_count": counters.get("conflicts"),
					"unprocessed_count": counters.get("unprocessed"),
					"warning_count": counters.get("warnings"),
					"stats_available": 1 if counters.get("total_rows") is not None else 0,
				}
			)
	doc = frappe.get_doc(payload)
	if structured_result and results and _has_field("results"):
		for item in results:
			doc.append(
				"results",
				{
					"row_number": item.get("row_number"),
					"source_doctype": item.get("source_doctype") or "",
					"source_reference": redact_secrets(item.get("source_reference") or "", secrets),
					"target_doctype": item.get("target_doctype") or "",
					"target_document": item.get("target_document") or "",
					"operation": _operation_label(item.get("operation")),
					"reason_code": item.get("reason_code") or "",
					"message": redact_secrets(item.get("message") or "", secrets),
					"severity": item.get("severity") or "Info",
					"source_docstatus": item.get("source_docstatus"),
					"dependency_reference": item.get("dependency_reference") or "",
					"previous_target_document": item.get("previous_target_document") or "",
				},
			)
	doc.insert(ignore_permissions=True)
	return doc.name


def persist_import_execution(
	result,
	*,
	direction,
	dealer,
	document_type,
	local_name,
	connection="",
	trigger_type="",
	secrets=(),
):
	"""Persist one authoritative import summary. Does not commit."""
	if result.get("sync_log"):
		return result.get("sync_log")
	counters = {
		"total_rows": result.get("total_rows"),
		"created": result.get("created"),
		"updated": result.get("updated"),
		"skipped": result.get("skipped"),
		"cancelled": result.get("cancelled"),
		"rejected": result.get("rejected"),
		"conflicts": result.get("conflicts"),
		"unprocessed": result.get("unprocessed"),
		"warnings": result.get("warnings"),
	}
	business = result.get("outcome") or "Failed"
	name = write_sync_log(
		direction=direction,
		dealer=dealer,
		document_type=document_type,
		local_name=local_name,
		outcome=legacy_outcome(business),
		message=result.get("message") or summary_message(counters, business),
		secrets=secrets,
		execution_id=result.get("execution_id") or "",
		business_outcome=business,
		technical_status=result.get("technical_status") or "",
		trigger_type=trigger_type or result.get("trigger_type") or "",
		site_identifier=result.get("site_identifier") or "",
		connection=connection,
		started_at=result.get("started_at") or "",
		completed_at=result.get("completed_at") or "",
		duration=result.get("duration"),
		counters=counters,
		results=result.get("results") or [],
		structured_result=1 if result.get("stats_available") else 0,
	)
	result["sync_log"] = name or ""
	if advances_last_successful_sync(business) and result.get("technical_status") != "Failed":
		mark_successful_sync(dealer)
	return name


def persist_import_failure(
	*,
	direction,
	dealer,
	document_type,
	local_name,
	message,
	secrets=(),
	execution_id="",
	trigger_type="",
	site_identifier="",
	connection="",
	started_at="",
	completed_at="",
	duration=None,
	result=None,
):
	"""Persist a failed import after the business rollback boundary. Does not commit."""
	payload = dict(result or {})
	payload.setdefault("execution_id", execution_id)
	payload.setdefault("outcome", "Failed")
	payload.setdefault("technical_status", "Failed")
	payload.setdefault("stats_available", 0)
	payload.setdefault("site_identifier", site_identifier)
	payload.setdefault("results", [])
	payload.setdefault("started_at", started_at)
	payload.setdefault("completed_at", completed_at)
	payload.setdefault("duration", duration)
	payload.setdefault("trigger_type", trigger_type)
	payload["message"] = message
	if payload.get("stats_available") and payload.get("results"):
		payload["outcome"] = "Failed"
		payload["technical_status"] = "Failed"
	return persist_import_execution(
		payload,
		direction=direction,
		dealer=dealer,
		document_type=document_type,
		local_name=local_name,
		connection=connection,
		trigger_type=trigger_type,
		secrets=secrets,
	)


def mark_successful_sync(dealer):
	if not dealer or not frappe.db.exists("Network Dealer", dealer):
		return
	if not frappe.db.has_column("Network Dealer", "last_successful_sync"):
		return
	frappe.db.set_value(
		"Network Dealer",
		dealer,
		"last_successful_sync",
		frappe.utils.now_datetime(),
		update_modified=False,
	)


def _has_field(fieldname):
	try:
		return bool(frappe.db.has_column("Dealer Sync Log", fieldname))
	except Exception:
		return False


def _operation_label(operation):
	labels = {
		"created": "Created",
		"updated": "Updated",
		"skipped": "Skipped",
		"cancelled": "Cancelled",
		"rejected": "Rejected",
		"conflict": "Conflict",
		"unprocessed": "Unprocessed",
	}
	return labels.get(operation, operation or "")
