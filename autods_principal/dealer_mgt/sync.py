# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Hourly pull of enabled Dealer Connection rows whose last Connect succeeded."""

import time

import frappe

from autods_principal.dealer_mgt.import_run import remember_sync_result
from autods_principal.dealer_mgt.sync_log import persist_scheduler_run
from autods_principal.dealer_mgt.sync_result import new_execution_id, scheduler_aggregate


SCHEDULED_METHOD = "autods_principal.dealer_mgt.sync.pull_enabled_connections"


def pull_enabled_connections():
	started_at = _now()
	started_mono = time.monotonic()
	run_id = new_execution_id()
	if not frappe.db.exists("DocType", "Dealer Connection"):
		summary = scheduler_aggregate([])
		return _finish_run(summary, run_id, started_at, started_mono)
	names = frappe.get_all(
		"Dealer Connection",
		filters={"enabled": 1, "last_connect_ok": 1},
		pluck="name",
	)
	results = []
	previous_trigger = getattr(frappe.flags, "autods_sync_trigger", "")
	frappe.flags.autods_sync_trigger = "Scheduled Pull"
	try:
		for name in names:
			results.append(_pull_one_dealer(name))
			_commit_dealer_boundary()
	finally:
		frappe.flags.autods_sync_trigger = previous_trigger
	summary = scheduler_aggregate(results)
	return _finish_run(summary, run_id, started_at, started_mono)


def _pull_one_dealer(name):
	doc = frappe.get_doc("Dealer Connection", name)
	_clear_sync_result()
	try:
		result = doc.pull_export() or {}
		result.setdefault("dealer", doc.dealer)
		result.setdefault("connection", name)
		return result
	except Exception as exc:
		frappe.log_error(title="Dealer Connection pull failed")
		stored = _stored_sync_result()
		if stored:
			stored.setdefault("dealer", doc.dealer)
			stored.setdefault("connection", name)
			stored.setdefault("outcome", "Failed")
			stored.setdefault("technical_status", "Failed")
			stored.setdefault("message", str(exc))
			return stored
		result = getattr(exc, "result", None)
		if isinstance(result, dict) and result:
			result.setdefault("dealer", doc.dealer)
			result.setdefault("connection", name)
			result.setdefault("outcome", "Failed")
			result.setdefault("technical_status", "Failed")
			result.setdefault("stats_available", 0)
			result.setdefault("message", str(exc))
			return result
		return {
			"dealer": doc.dealer,
			"connection": name,
			"outcome": "Failed",
			"technical_status": "Failed",
			"stats_available": 0,
			"message": str(exc),
		}


def _finish_run(summary, run_id, started_at, started_mono):
	summary["job"] = SCHEDULED_METHOD
	summary["execution_id"] = run_id
	summary["started_at"] = started_at
	summary["completed_at"] = _now()
	summary["duration"] = round(time.monotonic() - started_mono, 3)
	persist_scheduler_run(summary)
	remember_sync_result(summary)
	_commit_dealer_boundary()
	return summary


def _commit_dealer_boundary():
	frappe.db.commit()


def _stored_sync_result():
	flags = getattr(frappe, "flags", None)
	result = getattr(flags, "autods_sync_result", None) if flags is not None else None
	return dict(result) if isinstance(result, dict) else None


def _clear_sync_result():
	flags = getattr(frappe, "flags", None)
	if flags is not None:
		flags.autods_sync_result = None


def _now():
	try:
		return str(frappe.utils.now_datetime())
	except Exception:
		return ""
