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
from autods_principal.rules import PrincipalError


CHILD_RESULT_DOCTYPE = "Dealer Sync Result"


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
	stats_available=None,
	failure_reason_code="",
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
		known_stats = bool(stats_available) if stats_available is not None else bool(
			structured_result and counters and counters.get("total_rows") is not None
		)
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
		if _has_field("stats_available"):
			payload["stats_available"] = 1 if known_stats else 0
		if _has_field("failure_reason_code"):
			payload["failure_reason_code"] = failure_reason_code or ""
		if known_stats and counters:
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
				}
			)
	doc = frappe.get_doc(payload)
	if structured_result and results:
		if not _has_table_field("results", CHILD_RESULT_DOCTYPE):
			raise PrincipalError(
				"Dealer Sync Log is missing the Dealer Sync Result table field.",
				reason_code="UNEXPECTED_IMPORT_ERROR",
			)
		for item in results:
			child = {
				"row_number": item.get("row_number"),
				"source_doctype": item.get("source_doctype") or "",
				"source_reference": redact_secrets(item.get("source_reference") or "", secrets),
				"target_doctype": item.get("target_doctype") or "",
				"target_document": item.get("target_document") or "",
				"operation": _operation_label(item.get("operation")),
				"reason_code": item.get("reason_code") or "",
				"message": redact_secrets(item.get("message") or "", secrets),
				"severity": item.get("severity") or "Info",
				"source_docstatus": _persisted_source_docstatus(item),
				"dependency_reference": item.get("dependency_reference") or "",
				"previous_target_document": item.get("previous_target_document") or "",
			}
			if _child_has_field("source_docstatus_known"):
				child["source_docstatus_known"] = _persisted_source_docstatus_known(item)
			doc.append("results", child)
	doc.insert(ignore_permissions=True)
	if structured_result and results and len(getattr(doc, "results", []) or []) != len(results):
		raise PrincipalError(
			"Dealer Sync Result rows were not persisted.",
			reason_code="UNEXPECTED_IMPORT_ERROR",
		)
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
	stats_available = bool(result.get("stats_available"))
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
		structured_result=1,
		stats_available=stats_available,
		failure_reason_code=result.get("reason_code") or result.get("failure_reason_code") or "",
	)
	result["sync_log"] = name or ""
	result["structured_result"] = 1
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
	reason_code="",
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
	payload["structured_result"] = 1
	payload["message"] = message
	if reason_code:
		payload["reason_code"] = reason_code
	elif not payload.get("reason_code"):
		payload["reason_code"] = payload.get("failure_reason_code") or ""
	if payload.get("stats_available") and payload.get("results"):
		payload["outcome"] = "Failed"
		payload["technical_status"] = "Failed"
	name = persist_import_execution(
		payload,
		direction=direction,
		dealer=dealer,
		document_type=document_type,
		local_name=local_name,
		connection=connection,
		trigger_type=trigger_type,
		secrets=secrets,
	)
	if result is not None:
		result["sync_log"] = name or ""
		result["execution_id"] = payload.get("execution_id") or result.get("execution_id") or ""
		result["outcome"] = payload.get("outcome") or result.get("outcome")
		result["technical_status"] = payload.get("technical_status") or result.get("technical_status")
		result["stats_available"] = payload.get("stats_available")
		result["reason_code"] = payload.get("reason_code") or ""
		result["structured_result"] = 1
	return name


def persist_scheduler_run(summary, *, secrets=()):
	"""Persist one application-owned scheduler aggregate. Does not commit."""
	if not frappe.db.exists("DocType", "Dealer Sync Run"):
		raise PrincipalError("Dealer Sync Run is not installed.")
	if not _has_run_table_field("dealers", "Dealer Sync Run Dealer"):
		raise PrincipalError("Dealer Sync Run is missing the dealer result table field.")
	text = redact_secrets(summary.get("message") or _scheduler_message(summary), secrets)
	payload = {
		"doctype": "Dealer Sync Run",
		"naming_series": "DSRUN-.YYYY.-",
		"execution_id": summary.get("execution_id") or "",
		"scheduled_method": summary.get("job") or "",
		"started_at": summary.get("started_at") or None,
		"completed_at": summary.get("completed_at") or None,
		"duration": summary.get("duration"),
		"technical_status": summary.get("technical_status") or "",
		"business_outcome": summary.get("outcome") or "",
		"eligible_dealers": summary.get("eligible_dealers") or 0,
		"successful_dealers": summary.get("successful_dealers") or 0,
		"no_change_dealers": summary.get("no_change_dealers") or 0,
		"partial_dealers": summary.get("partial_dealers") or 0,
		"failed_dealers": summary.get("failed_dealers") or 0,
		"dealers_with_known_stats": summary.get("dealers_with_known_stats") or 0,
		"dealers_with_unknown_stats": summary.get("dealers_with_unknown_stats") or 0,
		"aggregate_stats_complete": 1 if summary.get("aggregate_stats_complete") else 0,
		"known_total_rows": summary.get("known_total_rows"),
		"known_created": summary.get("known_created"),
		"known_updated": summary.get("known_updated"),
		"known_skipped": summary.get("known_skipped"),
		"known_cancelled": summary.get("known_cancelled"),
		"known_rejected": summary.get("known_rejected"),
		"known_conflicts": summary.get("known_conflicts"),
		"known_unprocessed": summary.get("known_unprocessed"),
		"known_warnings": summary.get("known_warnings"),
		"message": text,
	}
	doc = frappe.get_doc(payload)
	for item in summary.get("dealers") or []:
		doc.append(
			"dealers",
			{
				"dealer": item.get("dealer") or "",
				"dealer_connection": item.get("connection") or "",
				"execution_id": item.get("execution_id") or "",
				"sync_log": item.get("sync_log") or "",
				"business_outcome": item.get("outcome") or "",
				"technical_status": item.get("technical_status") or "",
				"stats_available": 1 if item.get("stats_available") else 0,
				"failure_reason_code": item.get("reason_code") or item.get("failure_reason_code") or "",
			},
		)
	doc.insert(ignore_permissions=True)
	summary["sync_run"] = doc.name
	return doc.name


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


def _child_has_field(fieldname):
	try:
		meta = frappe.get_meta(CHILD_RESULT_DOCTYPE)
		return bool(meta and meta.get_field(fieldname))
	except Exception:
		return False


def _persisted_source_docstatus_known(item):
	if item.get("source_docstatus_known") in (1, "1", True):
		status = item.get("source_docstatus")
		if status in (0, 1, 2) and not isinstance(status, bool):
			return 1
	status = item.get("source_docstatus")
	if item.get("source_docstatus_known") in (None, "") and status in (0, 1, 2) and not isinstance(status, bool):
		return 1
	return 0


def _persisted_source_docstatus(item):
	"""Store a verified status. Unknown stays 0 on the Int column and known=0."""
	if _persisted_source_docstatus_known(item):
		return item.get("source_docstatus")
	return 0


def _has_table_field(fieldname, child_doctype):
	meta = frappe.get_meta("Dealer Sync Log")
	field = meta.get_field(fieldname) if meta else None
	return bool(field and field.fieldtype == "Table" and field.options == child_doctype)


def _has_run_table_field(fieldname, child_doctype):
	meta = frappe.get_meta("Dealer Sync Run")
	field = meta.get_field(fieldname) if meta else None
	return bool(field and field.fieldtype == "Table" and field.options == child_doctype)


def _operation_label(operation):
	labels = {
		"created": "Created",
		"updated": "Updated",
		"skipped": "Skipped",
		"cancelled": "Cancelled",
		"rejected": "Rejected",
		"conflict": "Conflict",
		"unprocessed": "Unprocessed",
		"Created": "Created",
		"Updated": "Updated",
		"Skipped": "Skipped",
		"Cancelled": "Cancelled",
		"Rejected": "Rejected",
		"Conflict": "Conflict",
		"Unprocessed": "Unprocessed",
	}
	return labels.get(operation, operation or "")


def _scheduler_message(summary):
	return (
		"Scheduled synchronization processed {eligible_dealers} dealers: "
		"success {successful_dealers}, no changes {no_change_dealers}, "
		"partial {partial_dealers}, failed {failed_dealers}. Outcome: {outcome}."
	).format(
		eligible_dealers=summary.get("eligible_dealers") or 0,
		successful_dealers=summary.get("successful_dealers") or 0,
		no_change_dealers=summary.get("no_change_dealers") or 0,
		partial_dealers=summary.get("partial_dealers") or 0,
		failed_dealers=summary.get("failed_dealers") or 0,
		outcome=summary.get("outcome") or "",
	)
