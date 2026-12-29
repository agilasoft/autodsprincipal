# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""One authoritative import execution: apply rows, persist one summary, keep diagnostics."""

import time

import frappe

from autods_principal.autods_remote import redact_secrets
from autods_principal.dealer_mgt.autods_apply import apply_rows
from autods_principal.dealer_mgt.sync_log import persist_import_execution, persist_import_failure
from autods_principal.dealer_mgt.sync_result import (
	ImportInterrupted,
	build_import_result,
	mark_uncommitted_as_unprocessed,
	new_execution_id,
	reason_code_for,
)
from autods_principal.rules import PrincipalError


def current_trigger(default="Manual Pull"):
	flags = getattr(frappe, "flags", None)
	value = getattr(flags, "autods_sync_trigger", "") if flags is not None else ""
	return value or default


def run_logged_import(
	*,
	dealer,
	payload,
	direction,
	document_type,
	local_name,
	connection="",
	trigger_type="",
	secrets=(),
	allow_empty=True,
	idempotent=True,
	commit_on_failure=False,
):
	execution_id = new_execution_id()
	started_at = _now()
	started_mono = time.monotonic()
	trigger = trigger_type or current_trigger()
	try:
		result = apply_rows(
			dealer,
			payload,
			allow_empty=allow_empty,
			idempotent=idempotent,
			execution_id=execution_id,
			trigger_type=trigger,
		)
		_stamp(result, started_at, started_mono, dealer, connection, trigger)
		persist_import_execution(
			result,
			direction=direction,
			dealer=dealer,
			document_type=document_type,
			local_name=local_name,
			connection=connection,
			trigger_type=trigger,
			secrets=secrets,
		)
		return result
	except ImportInterrupted as exc:
		_rollback()
		partial = dict(exc.result or {})
		partial["results"] = mark_uncommitted_as_unprocessed(partial.get("results") or [])
		partial["execution_id"] = execution_id
		partial["technical_status"] = "Failed"
		partial["outcome"] = "Failed"
		partial["stats_available"] = 1
		_stamp(partial, started_at, started_mono, dealer, connection, trigger)
		message = redact_secrets(str(exc), secrets)
		persist_import_failure(
			direction=direction,
			dealer=dealer,
			document_type=document_type,
			local_name=local_name,
			message=message,
			secrets=secrets,
			execution_id=execution_id,
			trigger_type=trigger,
			site_identifier=partial.get("site_identifier") or "",
			connection=connection,
			started_at=partial.get("started_at") or "",
			completed_at=partial.get("completed_at") or "",
			duration=partial.get("duration"),
			result=partial,
		)
		if commit_on_failure:
			_commit()
		raise
	except PrincipalError as exc:
		message = redact_secrets(str(exc), secrets)
		failed = build_import_result(
			results=[],
			site_identifier="",
			execution_id=execution_id,
			technical_status="Failed",
			stats_available=False,
			trigger_type=trigger,
			dealer=dealer,
			connection=connection,
		)
		_stamp(failed, started_at, started_mono, dealer, connection, trigger)
		failed["reason_code"] = reason_code_for(exc)
		persist_import_failure(
			direction=direction,
			dealer=dealer,
			document_type=document_type,
			local_name=local_name,
			message=message,
			secrets=secrets,
			execution_id=execution_id,
			trigger_type=trigger,
			connection=connection,
			started_at=failed.get("started_at") or "",
			completed_at=failed.get("completed_at") or "",
			duration=failed.get("duration"),
			result=failed,
		)
		if commit_on_failure:
			_commit()
		raise
	except Exception as exc:
		_rollback()
		message = redact_secrets(str(exc), secrets)
		failed = build_import_result(
			results=[],
			execution_id=execution_id,
			technical_status="Failed",
			stats_available=False,
			trigger_type=trigger,
			dealer=dealer,
			connection=connection,
		)
		_stamp(failed, started_at, started_mono, dealer, connection, trigger)
		persist_import_failure(
			direction=direction,
			dealer=dealer,
			document_type=document_type,
			local_name=local_name,
			message=message,
			secrets=secrets,
			execution_id=execution_id,
			trigger_type=trigger,
			connection=connection,
			started_at=failed.get("started_at") or "",
			completed_at=failed.get("completed_at") or "",
			duration=failed.get("duration"),
			result=failed,
		)
		if commit_on_failure:
			_commit()
		raise


def _stamp(result, started_at, started_mono, dealer, connection, trigger):
	result["execution_id"] = result.get("execution_id") or ""
	result["started_at"] = started_at
	result["completed_at"] = _now()
	result["duration"] = round(time.monotonic() - started_mono, 3)
	result["dealer"] = dealer
	result["connection"] = connection
	result["trigger_type"] = trigger
	return result


def _now():
	try:
		return str(frappe.utils.now_datetime())
	except Exception:
		return ""


def _rollback():
	try:
		frappe.db.rollback()
	except Exception:
		return


def _commit():
	try:
		frappe.db.commit()
	except Exception:
		return
