# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Structured import outcomes, counters, and business classification.

This module does not import Frappe. Counters come from row results, never from
the legacy accepted total.
"""

from autods_principal.rules import PrincipalError, clean

OPERATIONS = (
	"created",
	"updated",
	"skipped",
	"cancelled",
	"rejected",
	"conflict",
	"unprocessed",
)
SUCCESS_OPERATIONS = ("created", "updated", "skipped", "cancelled")
FAILURE_OPERATIONS = ("rejected", "conflict", "unprocessed")
BUSINESS_OUTCOMES = ("Success", "No Changes", "Partial Success", "Failed")
TECHNICAL_STATUSES = ("Complete", "Failed")
TRIGGER_TYPES = ("Manual Pull", "Scheduled Pull", "File Import", "Inbound Export")

REASON_CREATED = "CREATED"
REASON_ALREADY_IMPORTED = "ALREADY_IMPORTED"
REASON_MISSING_MAKE = "MISSING_MAKE"
REASON_MISSING_DEALER_APPOINTMENT = "MISSING_DEALER_APPOINTMENT"
REASON_APPOINTMENT_DATE_NOT_COVERED = "APPOINTMENT_DATE_NOT_COVERED"
REASON_MISSING_DELIVERY_DEPENDENCY = "MISSING_DELIVERY_DEPENDENCY"
REASON_DUPLICATE_DELIVERY = "DUPLICATE_DELIVERY"
REASON_INVALID_SOURCE_DOCSTATUS = "INVALID_SOURCE_DOCSTATUS"
REASON_INVALID_EXPORT_CONTRACT = "INVALID_EXPORT_CONTRACT"
REASON_SITE_IDENTITY_MISMATCH = "SITE_IDENTITY_MISMATCH"
REASON_DEALER_IDENTITY_MISMATCH = "DEALER_IDENTITY_MISMATCH"
REASON_AUTHENTICATION_FAILED = "AUTHENTICATION_FAILED"
REASON_REMOTE_TIMEOUT = "REMOTE_TIMEOUT"
REASON_REMOTE_REQUEST_FAILED = "REMOTE_REQUEST_FAILED"
REASON_SOURCE_CANCELLED = "SOURCE_CANCELLED"
REASON_UNKNOWN_SOURCE_CANCELLATION = "UNKNOWN_SOURCE_CANCELLATION"
REASON_UNEXPECTED_IMPORT_ERROR = "UNEXPECTED_IMPORT_ERROR"
REASON_ALREADY_REPORTED = "ALREADY_REPORTED"
REASON_STATS_UNAVAILABLE = "STATS_UNAVAILABLE"

MISSING_DELIVERY_MESSAGE = (
	"No matching non-cancelled retail delivery exists for this dealer and chassis."
)

MESSAGE_REASON_CODES = {
	"Make was not found.": REASON_MISSING_MAKE,
	"Make is required.": REASON_MISSING_MAKE,
	"The dealer is not appointed for that make.": REASON_MISSING_DEALER_APPOINTMENT,
	"An On AutoDS claim needs an accepted retail delivery.": REASON_MISSING_DELIVERY_DEPENDENCY,
	"On AutoDS claim has no accepted retail delivery.": REASON_MISSING_DELIVERY_DEPENDENCY,
	MISSING_DELIVERY_MESSAGE: REASON_MISSING_DELIVERY_DEPENDENCY,
	"This chassis is already reported for that make.": REASON_DUPLICATE_DELIVERY,
	"This AutoDS delivery is already reported.": REASON_ALREADY_REPORTED,
	"This AutoDS claim is already reported.": REASON_ALREADY_REPORTED,
	"Cancelled AutoDS delivery has no principal report.": REASON_UNKNOWN_SOURCE_CANCELLATION,
	"Cancelled AutoDS claim has no principal claim.": REASON_UNKNOWN_SOURCE_CANCELLATION,
	"The export site identifier does not match this dealer.": REASON_SITE_IDENTITY_MISMATCH,
	"The export dealer does not match this Network Dealer.": REASON_DEALER_IDENTITY_MISMATCH,
	"The export dealer code does not match this dealer.": REASON_DEALER_IDENTITY_MISMATCH,
	"AutoDS login failed.": REASON_AUTHENTICATION_FAILED,
	"The AutoDS request exceeded the time limit.": REASON_REMOTE_TIMEOUT,
	"The dealer request exceeded the time limit.": REASON_REMOTE_TIMEOUT,
	"The AutoDS site could not be reached.": REASON_REMOTE_REQUEST_FAILED,
	"The dealer site could not be reached.": REASON_REMOTE_REQUEST_FAILED,
	"Only a submitted Vehicle Delivery Note is a network fact.": REASON_INVALID_SOURCE_DOCSTATUS,
	"Only a submitted Warranty Claim is a network fact.": REASON_INVALID_SOURCE_DOCSTATUS,
	"Vehicle Delivery Note docstatus must be 1 or 2.": REASON_INVALID_SOURCE_DOCSTATUS,
	"Warranty Claim docstatus must be 1 or 2.": REASON_INVALID_SOURCE_DOCSTATUS,
	"docstatus is required.": REASON_INVALID_SOURCE_DOCSTATUS,
	"docstatus must be 0, 1, or 2.": REASON_INVALID_SOURCE_DOCSTATUS,
}

CATEGORY_REASON_CODES = {
	"timeout": REASON_REMOTE_TIMEOUT,
	"auth": REASON_AUTHENTICATION_FAILED,
	"destination": REASON_REMOTE_REQUEST_FAILED,
	"dns": REASON_REMOTE_REQUEST_FAILED,
	"tls": REASON_REMOTE_REQUEST_FAILED,
	"status": REASON_REMOTE_REQUEST_FAILED,
	"json": REASON_INVALID_EXPORT_CONTRACT,
}


class ImportInterrupted(Exception):
	"""Unexpected import interruption. Partial in-memory results may be attached."""

	def __init__(self, message, result=None):
		super().__init__(message)
		self.result = result or {}
		self.reason_code = REASON_UNEXPECTED_IMPORT_ERROR


class SyncExecutionError(PrincipalError):
	"""Import or retrieval failed after a structured summary was persisted."""

	def __init__(self, message, result=None, category="configuration", reason_code=""):
		result = result or {}
		super().__init__(
			message,
			category=category,
			reason_code=reason_code or result.get("reason_code") or REASON_UNEXPECTED_IMPORT_ERROR,
		)
		self.result = result


def new_execution_id():
	import uuid

	return uuid.uuid4().hex


def row_result(
	*,
	row_number,
	source_doctype,
	source_reference,
	target_doctype="",
	target_document="",
	operation,
	reason_code,
	message,
	severity="Info",
	source_docstatus=None,
	source_docstatus_known=None,
	dependency_reference="",
	previous_target_document="",
	warning=0,
):
	if operation not in OPERATIONS:
		raise ValueError("Unsupported row operation.")
	status, known = _source_status_pair(source_docstatus, source_docstatus_known)
	return {
		"row_number": row_number,
		"source_doctype": source_doctype or "",
		"source_reference": clean(source_reference),
		"target_doctype": target_doctype or "",
		"target_document": target_document or "",
		"operation": operation,
		"reason_code": reason_code or "",
		"message": message or "",
		"severity": severity or "Info",
		"source_docstatus": status,
		"source_docstatus_known": known,
		"dependency_reference": dependency_reference or "",
		"previous_target_document": previous_target_document or "",
		"warning": 1 if warning else 0,
	}


def _source_status_pair(source_docstatus, source_docstatus_known=None):
	"""Keep a verified 0/1/2 status distinct from an unknown value."""
	if isinstance(source_docstatus, bool) or source_docstatus not in (0, 1, 2):
		return None, 0
	if source_docstatus_known in (0, "0", False):
		return None, 0
	return source_docstatus, 1


def reason_code_for(exc, default=REASON_UNEXPECTED_IMPORT_ERROR):
	code = clean(getattr(exc, "reason_code", ""))
	if code:
		return code
	message = clean(str(exc))
	if message in MESSAGE_REASON_CODES:
		return MESSAGE_REASON_CODES[message]
	if "already reported" in message.lower() and "chassis" in message.lower():
		return REASON_DUPLICATE_DELIVERY
	if "export" in message.lower() and (
		"contract" in message.lower()
		or "json" in message.lower()
		or "field" in message.lower()
		or "must be" in message.lower()
	):
		return REASON_INVALID_EXPORT_CONTRACT
	category = clean(getattr(exc, "category", ""))
	if category in CATEGORY_REASON_CODES:
		return CATEGORY_REASON_CODES[category]
	if isinstance(exc, PrincipalError):
		return REASON_INVALID_EXPORT_CONTRACT if "export" in message.lower() else default
	return default


def empty_counters():
	return {
		"total_rows": 0,
		"created": 0,
		"updated": 0,
		"skipped": 0,
		"cancelled": 0,
		"rejected": 0,
		"conflicts": 0,
		"unprocessed": 0,
		"warnings": 0,
		"accepted": 0,
		"row_count": 0,
	}


def unavailable_counters():
	counters = empty_counters()
	for key in counters:
		counters[key] = None
	return counters


def counters_from_results(results, *, total_rows=None):
	"""Count each terminal operation from row results.

	Warnings are separate: a created or skipped row may also carry a warning.
	updated stays zero unless a row result actually reports an update.
	"""
	counters = empty_counters()
	rows = list(results or [])
	counters["total_rows"] = len(rows) if total_rows is None else int(total_rows)
	counters["row_count"] = counters["total_rows"]
	for item in rows:
		operation = item.get("operation")
		if operation == "created":
			counters["created"] += 1
		elif operation == "updated":
			counters["updated"] += 1
		elif operation == "skipped":
			counters["skipped"] += 1
		elif operation == "cancelled":
			counters["cancelled"] += 1
		elif operation == "rejected":
			counters["rejected"] += 1
		elif operation == "conflict":
			counters["conflicts"] += 1
		elif operation == "unprocessed":
			counters["unprocessed"] += 1
		if item.get("warning"):
			counters["warnings"] += 1
	counters["accepted"] = (
		counters["created"] + counters["updated"] + counters["skipped"] + counters["cancelled"]
	)
	return counters


def counters_reconcile(counters):
	if not counters or counters.get("total_rows") is None:
		return False
	total = (
		int(counters.get("created") or 0)
		+ int(counters.get("updated") or 0)
		+ int(counters.get("skipped") or 0)
		+ int(counters.get("cancelled") or 0)
		+ int(counters.get("rejected") or 0)
		+ int(counters.get("conflicts") or 0)
		+ int(counters.get("unprocessed") or 0)
	)
	return total == int(counters.get("total_rows") or 0)


def classify_outcome(counters, *, technical_status="Complete", stats_available=True):
	"""Classify the business outcome from reconciled counters.

	A valid empty export is No Changes. Success requires at least one created,
	updated, or cancelled row and no rejected, conflict, or unprocessed rows.
	"""
	if technical_status == "Failed" or not stats_available:
		return "Failed"
	if not counters_reconcile(counters):
		return "Failed"
	failed = (
		int(counters.get("rejected") or 0)
		+ int(counters.get("conflicts") or 0)
		+ int(counters.get("unprocessed") or 0)
	)
	recognized = (
		int(counters.get("created") or 0)
		+ int(counters.get("updated") or 0)
		+ int(counters.get("skipped") or 0)
		+ int(counters.get("cancelled") or 0)
	)
	changed = (
		int(counters.get("created") or 0)
		+ int(counters.get("updated") or 0)
		+ int(counters.get("cancelled") or 0)
	)
	if failed and recognized:
		return "Partial Success"
	if failed:
		return "Failed"
	if changed:
		return "Success"
	return "No Changes"


def legacy_outcome(business_outcome):
	if business_outcome in ("Success", "No Changes"):
		return "Success"
	return "Failed"


def advances_last_successful_sync(business_outcome):
	return business_outcome in ("Success", "No Changes")


def exceptions_from_results(results):
	exceptions = []
	for item in results or []:
		if item.get("operation") != "rejected":
			continue
		exceptions.append(
			{
				"row_number": item.get("row_number"),
				"reason": item.get("message") or "",
				"raw_line": item.get("source_reference") or "",
				"reason_code": item.get("reason_code") or "",
			}
		)
	return exceptions


def summary_message(counters, outcome):
	if not counters or counters.get("total_rows") is None:
		return "Synchronization failed. Source row counts are unavailable. Outcome: {0}.".format(outcome)
	return (
		"Processed {total_rows} rows: created {created}, updated {updated}, skipped {skipped}, "
		"cancelled {cancelled}, rejected {rejected}, conflicts {conflicts}, unprocessed {unprocessed}. "
		"Outcome: {outcome}."
	).format(outcome=outcome, **{key: counters.get(key) or 0 for key in empty_counters()})


def build_import_result(
	*,
	results,
	site_identifier="",
	execution_id="",
	technical_status="Complete",
	stats_available=True,
	total_rows=None,
	trigger_type="",
	sync_log="",
	started_at="",
	completed_at="",
	duration=None,
	dealer="",
	connection="",
):
	if stats_available:
		counters = counters_from_results(results, total_rows=total_rows)
	else:
		counters = unavailable_counters()
	outcome = classify_outcome(
		counters if stats_available else empty_counters(),
		technical_status=technical_status,
		stats_available=stats_available,
	)
	payload = {
		"execution_id": execution_id or "",
		"outcome": outcome,
		"technical_status": technical_status,
		"stats_available": 1 if stats_available else 0,
		"site_identifier": site_identifier or "",
		"exceptions": exceptions_from_results(results) if stats_available else [],
		"results": list(results or []),
		"trigger_type": trigger_type or "",
		"sync_log": sync_log or "",
		"started_at": started_at or "",
		"completed_at": completed_at or "",
		"duration": duration,
		"dealer": dealer or "",
		"connection": connection or "",
		"message": summary_message(counters, outcome),
		"structured_result": 1,
		"reason_code": "",
	}
	payload.update(counters)
	payload["legacy_outcome"] = legacy_outcome(outcome)
	return payload


def mark_uncommitted_as_unprocessed(results):
	"""After rollback, created or cancelled rows are no longer committed facts."""
	rewritten = []
	for item in results or []:
		row = dict(item)
		if row.get("operation") in ("created", "updated", "cancelled"):
			previous = row.get("target_document") or row.get("previous_target_document") or ""
			row["previous_target_document"] = previous
			row["target_document"] = ""
			row["operation"] = "unprocessed"
			row["reason_code"] = REASON_UNEXPECTED_IMPORT_ERROR
			row["message"] = "The import was interrupted before this row was committed."
			row["severity"] = "Error"
		rewritten.append(row)
	return rewritten


KNOWN_COUNTER_KEYS = (
	"created",
	"updated",
	"skipped",
	"cancelled",
	"rejected",
	"conflicts",
	"unprocessed",
	"warnings",
	"total_rows",
)


def classify_scheduler_outcome(outcomes):
	"""Classify a scheduler aggregate from explicit dealer business outcomes."""
	values = list(outcomes or [])
	if not values:
		return "No Changes"
	unique = set(values)
	if unique == {"Failed"}:
		return "Failed"
	if "Partial Success" in unique or "Failed" in unique:
		return "Partial Success"
	if "Success" in unique:
		return "Success"
	return "No Changes"


def scheduler_aggregate(dealer_results):
	summary = {
		"eligible_dealers": 0,
		"successful_dealers": 0,
		"no_change_dealers": 0,
		"partial_dealers": 0,
		"failed_dealers": 0,
		"deferred_dealers": 0,
		"dealers_with_known_stats": 0,
		"dealers_with_unknown_stats": 0,
		"aggregate_stats_complete": 1,
		"created": 0,
		"updated": 0,
		"skipped": 0,
		"cancelled": 0,
		"rejected": 0,
		"conflicts": 0,
		"unprocessed": 0,
		"warnings": 0,
		"total_rows": 0,
		"known_created": 0,
		"known_updated": 0,
		"known_skipped": 0,
		"known_cancelled": 0,
		"known_rejected": 0,
		"known_conflicts": 0,
		"known_unprocessed": 0,
		"known_warnings": 0,
		"known_total_rows": 0,
		"technical_status": "Complete",
		"outcome": "No Changes",
		"dealers": [],
	}
	outcomes = []
	technical_failed = False
	for item in dealer_results or []:
		summary["eligible_dealers"] += 1
		outcome = item.get("outcome") or "Failed"
		outcomes.append(outcome)
		if item.get("technical_status") == "Failed":
			technical_failed = True
		if outcome == "Success":
			summary["successful_dealers"] += 1
		elif outcome == "No Changes":
			summary["no_change_dealers"] += 1
		elif outcome == "Partial Success":
			summary["partial_dealers"] += 1
		else:
			summary["failed_dealers"] += 1
		known = bool(item.get("stats_available")) and item.get("total_rows") is not None
		if known:
			summary["dealers_with_known_stats"] += 1
			for key in KNOWN_COUNTER_KEYS:
				value = int(item.get(key) or 0)
				summary[key] += value
				summary["known_" + key] += value
		else:
			summary["dealers_with_unknown_stats"] += 1
		summary["dealers"].append(
			{
				"dealer": item.get("dealer") or "",
				"connection": item.get("connection") or "",
				"execution_id": item.get("execution_id") or "",
				"sync_log": item.get("sync_log") or "",
				"outcome": outcome,
				"technical_status": item.get("technical_status") or "",
				"stats_available": 1 if known else 0,
				"reason_code": item.get("reason_code") or item.get("failure_reason_code") or "",
			}
		)
	if technical_failed:
		summary["technical_status"] = "Failed"
	if summary["dealers_with_unknown_stats"]:
		summary["aggregate_stats_complete"] = 0
	elif not summary["eligible_dealers"]:
		summary["aggregate_stats_complete"] = 1
	summary["outcome"] = classify_scheduler_outcome(outcomes)
	return summary
