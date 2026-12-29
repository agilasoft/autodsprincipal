# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""One authoritative import execution: apply rows, persist one summary, keep diagnostics."""

import time

import frappe

from autods_principal.autods_remote import redact_secrets
from autods_principal.dealer_mgt.autods_apply import apply_rows
from autods_principal.dealer_mgt.sync_log import persist_import_execution, persist_import_failure
from autods_principal.dealer_mgt.sync_result import (
	REASON_UNEXPECTED_IMPORT_ERROR,
	ImportInterrupted,
	SyncExecutionError,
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


def remember_sync_result(result):
	flags = getattr(frappe, "flags", None)
	if flags is not None:
		flags.autods_sync_result = result
	return result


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
	execution_id="",
	started_at="",
	started_mono=None,
):
	execution_id = execution_id or new_execution_id()
	started_at = started_at or _now()
	started_mono = time.monotonic() if started_mono is None else started_mono
	trigger = trigger_type or current_trigger()
	save_point = _savepoint_name(execution_id)
	_savepoint(save_point)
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
		_release_savepoint(save_point)
		return remember_sync_result(result)
	except ImportInterrupted as exc:
		_rollback(save_point)
		partial = _rebuild_interrupted_result(
			exc.result or {},
			execution_id=execution_id,
			started_at=started_at,
			started_mono=started_mono,
			dealer=dealer,
			connection=connection,
			trigger=trigger,
		)
		message = redact_secrets(str(exc), secrets)
		name = persist_import_failure(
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
			reason_code=REASON_UNEXPECTED_IMPORT_ERROR,
		)
		partial["sync_log"] = name or partial.get("sync_log") or ""
		remember_sync_result(partial)
		if commit_on_failure:
			_commit()
		raise ImportInterrupted(message, partial) from exc
	except PrincipalError as exc:
		_rollback(save_point)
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
			reason_code=failed.get("reason_code") or "",
		)
		remember_sync_result(failed)
		if commit_on_failure:
			_commit()
		raise SyncExecutionError(message, failed, category=getattr(exc, "category", "configuration")) from exc
	except Exception as exc:
		_rollback(save_point)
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
		failed["reason_code"] = REASON_UNEXPECTED_IMPORT_ERROR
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
			reason_code=REASON_UNEXPECTED_IMPORT_ERROR,
		)
		remember_sync_result(failed)
		if commit_on_failure:
			_commit()
		raise SyncExecutionError(message, failed, reason_code=REASON_UNEXPECTED_IMPORT_ERROR) from exc


def _rebuild_interrupted_result(partial, *, execution_id, started_at, started_mono, dealer, connection, trigger):
	results = mark_uncommitted_as_unprocessed(partial.get("results") or [])
	rebuilt = build_import_result(
		results=results,
		site_identifier=partial.get("site_identifier") or "",
		execution_id=execution_id,
		technical_status="Failed",
		stats_available=True,
		trigger_type=trigger,
		dealer=dealer,
		connection=connection,
	)
	_stamp(rebuilt, started_at, started_mono, dealer, connection, trigger)
	rebuilt["reason_code"] = REASON_UNEXPECTED_IMPORT_ERROR
	rebuilt["outcome"] = "Failed"
	rebuilt["technical_status"] = "Failed"
	rebuilt["stats_available"] = 1
	return rebuilt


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


def _savepoint_name(execution_id):
	token = "".join(ch for ch in str(execution_id or "import") if ch.isalnum())[:24] or "import"
	return "autods_" + token


def _savepoint(name):
	savepoint = getattr(frappe.db, "savepoint", None)
	if not callable(savepoint):
		raise PrincipalError("The database savepoint API is unavailable.")
	savepoint(name)


def _release_savepoint(name):
	release = getattr(frappe.db, "release_savepoint", None)
	if callable(release):
		release(name)


def _rollback(save_point=None):
	if save_point:
		frappe.db.rollback(save_point=save_point)
		return
	frappe.db.rollback()


def _commit():
	frappe.db.commit()
