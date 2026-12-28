# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Read-only AutoDS export preview. This module does not persist records."""

from __future__ import annotations

from datetime import datetime, timezone

from autods_principal.autods_contract import (
	inspect_claim_row,
	inspect_delivery_row,
	inspect_export_header,
	map_claim,
	map_delivery,
	require_autods_dealer,
)
from autods_principal.autods_remote import fetch_export, logged_user, require_https_url
from autods_principal.integrations.https_transport import sanitize_payload
from autods_principal.rules import (
	PrincipalError,
	appointment_covers,
	claim_validation_findings,
	clean,
	credentials_bound_to,
	delivery_validation_findings,
)

MAX_PREVIEW_ROWS = 500
MAX_UI_ROWS = 100
PREVIEW_NOTE = (
	"This preview does not guarantee the later Pull Export result. "
	"Local or remote data may change before import."
)
APPOINTMENT_NOTE = (
	"Delivery dates show when coverage is required. They are not proof of the "
	"authorized appointment start date. Confirm Make codes and dealer authorization "
	"before creating master data."
)

READY = "ready_for_import"
READY_AFTER = "ready_after_dependency"
ALREADY = "already_imported"
CANCEL = "ready_for_cancellation"
BLOCKED = "blocked"
UNKNOWN = "cannot_determine"


def preview_remote_export(
	connection,
	snapshot,
	*,
	enabled=True,
	opener=None,
	transport=None,
	previewed_at=None,
):
	"""Authenticate, fetch the fixed export, and analyze it without writing."""
	secrets = (connection.get("api_key") or "", connection.get("api_secret") or "")
	remote_url = clean(connection.get("autods_url"))
	dealer = clean(snapshot.get("dealer"))
	site = clean(snapshot.get("site_identifier"))
	code = clean(snapshot.get("dealer_code") or dealer)

	def finish(status, import_readiness, **extra):
		result = {
			"status": status,
			"import_readiness": import_readiness,
			"previewed_at": previewed_at or _now(),
			"dealer": dealer,
			"remote_url": remote_url,
			"site_identifier": site,
			"dealer_code": code,
			"summary": extra.pop("summary", _empty_summary()),
			"deliveries": extra.pop("deliveries", []),
			"claims": extra.pop("claims", []),
			"master_data_gaps": extra.pop("master_data_gaps", _empty_gaps()),
			"findings": extra.pop("findings", []),
			"recommendations": extra.pop("recommendations", []),
			"truncated": extra.pop("truncated", False),
			"row_limit": MAX_PREVIEW_ROWS,
			"ui_row_limit": MAX_UI_ROWS,
			"guarantee": PREVIEW_NOTE,
		}
		result.update(extra)
		return sanitize_payload(result, secrets)

	def fail(code_name, message, recommendation):
		return finish(
			"failed",
			"unknown",
			findings=[{"code": code_name, "message": message, "recommendation": recommendation}],
			recommendations=[recommendation] if recommendation else [],
		)

	if not enabled:
		return fail(
			"disabled_connection",
			"The Dealer Connection is not enabled.",
			"Enable the Dealer Connection, then run Preview Remote Export again.",
		)
	try:
		remote_url = require_https_url(connection.get("autods_url"))
	except PrincipalError as exc:
		return fail(
			"invalid_url",
			str(exc),
			"Set AutoDS URL to an HTTPS site address with no path, query, or credentials.",
		)
	if not secrets[0] or not secrets[1]:
		return fail(
			"missing_credentials",
			"API Key and API Secret are required.",
			"Enter both API credentials on the Dealer Connection and save.",
		)
	if not credentials_bound_to(remote_url, connection.get("credential_destination")):
		return fail(
			"unbound_credentials",
			"Stored credentials are not authorized for this endpoint.",
			"Re-enter both API credentials for the current AutoDS URL, then save.",
		)
	try:
		require_autods_dealer(
			participation=snapshot.get("participation"),
			site_identifier=snapshot.get("site_identifier"),
		)
	except PrincipalError as exc:
		return fail("invalid_export_contract", str(exc), "Use an On AutoDS dealer with a Site Identifier.")

	bound = dict(connection)
	bound["autods_url"] = remote_url
	try:
		logged_user(bound, opener=opener, transport=transport, classify_http=True)
	except PrincipalError as exc:
		return fail(*_classify_remote_error(exc, login=True))
	try:
		payload = fetch_export(bound, opener=opener, transport=transport)
	except PrincipalError as exc:
		return fail(*_classify_remote_error(exc, login=False))

	try:
		header = inspect_export_header(payload, dealer_site=site, allow_empty=True)
	except PrincipalError as exc:
		message = str(exc)
		code_name = (
			"dealer_identity_mismatch"
			if "site identifier does not match" in message.lower()
			else "invalid_export_contract"
		)
		return fail(
			code_name,
			message,
			"Confirm the remote export contract and that Site Identifier matches this Network Dealer.",
		)

	row_count = len(header["deliveries"]) + len(header["claims"])
	if row_count > MAX_PREVIEW_ROWS:
		return fail(
			"oversized_export",
			"The remote export exceeds the preview row limit of {0}.".format(MAX_PREVIEW_ROWS),
			"Reduce the remote export size, then run Preview Remote Export again.",
		)
	analyzed = analyze_export_preview(header, snapshot, previewed_at=previewed_at)
	analyzed["remote_url"] = remote_url
	analyzed["dealer_code"] = code
	if snapshot.get("truncated"):
		analyzed["status"] = "incomplete"
		analyzed["truncated"] = True
		analyzed["findings"].append(
			{
				"code": "incomplete_preview",
				"message": "Local master data or transaction reads reached the preview lookup limit.",
				"recommendation": "Narrow the local record volume or review remaining rows outside this preview.",
			}
		)
	return sanitize_payload(analyzed, secrets)


def analyze_export_preview(header, snapshot, previewed_at=None):
	"""Compare a validated export with a local snapshot. Does not write."""
	dealer = clean(snapshot.get("dealer"))
	deliveries = []
	claims = []
	memory = _Memory(snapshot)
	findings = []
	recommendations = [PREVIEW_NOTE, APPOINTMENT_NOTE]

	for row in header.get("deliveries") or []:
		deliveries.append(_preview_delivery(row, snapshot, memory))
	for row in header.get("claims") or []:
		claims.append(_preview_claim(row, snapshot, memory, deliveries))

	gaps = _master_data_gaps(dealer, deliveries, claims, snapshot)
	summary = _summary(deliveries, claims)
	readiness = _import_readiness(summary)
	if gaps["missing_makes"] or gaps["missing_appointments"] or gaps["appointment_date_gaps"]:
		findings.append(
			{
				"code": "master_data_gaps",
				"message": "One or more deliveries need Make or Dealer Make Appointment master data.",
				"recommendation": APPOINTMENT_NOTE,
			}
		)
	if gaps["missing_delivery_dependencies"]:
		findings.append(
			{
				"code": "missing_delivery_dependencies",
				"message": "One or more claims have no matching captured or importable delivery.",
				"recommendation": "Import or capture the matching delivery before the claim, or correct the chassis.",
			}
		)
	if summary["blocked_deliveries"] and summary["blocked_claims"]:
		recommendations.append(
			"Resolving blocked deliveries may unblock claims that depend on those chassis numbers."
		)
	recommendations.append(
		"Correct master data through the normal Make and Dealer Make Appointment forms. Preview does not create records."
	)
	return {
		"status": "success",
		"import_readiness": readiness,
		"previewed_at": previewed_at or _now(),
		"dealer": dealer,
		"remote_url": "",
		"site_identifier": clean(header.get("site_identifier")),
		"dealer_code": clean(snapshot.get("dealer_code") or dealer),
		"summary": summary,
		"deliveries": deliveries,
		"claims": claims,
		"master_data_gaps": gaps,
		"findings": findings,
		"recommendations": recommendations,
		"truncated": False,
		"row_limit": MAX_PREVIEW_ROWS,
		"ui_row_limit": MAX_UI_ROWS,
		"guarantee": PREVIEW_NOTE,
	}


class _Memory:
	def __init__(self, snapshot):
		self.snapshot = snapshot
		self.imported_delivery_refs = set()
		self.imported_claim_refs = set()
		self.captured = {}
		self.duplicates = set()
		for row in snapshot.get("deliveries") or []:
			if int(row.get("docstatus") or 0) >= 2:
				continue
			chassis = clean(row.get("chassis"))
			make = clean(row.get("make"))
			dealer = clean(row.get("dealer"))
			if dealer == clean(snapshot.get("dealer")) and chassis:
				self.captured.setdefault(chassis, []).append(row)
			if make and chassis:
				self.duplicates.add((make, chassis))
			ref = clean(row.get("dealer_document_reference"))
			if dealer == clean(snapshot.get("dealer")) and ref:
				self.imported_delivery_refs.add(ref)
		for row in snapshot.get("claims") or []:
			if int(row.get("docstatus") or 0) >= 2:
				continue
			ref = clean(row.get("dealer_document_reference"))
			if clean(row.get("dealer")) == clean(snapshot.get("dealer")) and ref:
				self.imported_claim_refs.add(ref)

	def existing_delivery(self, reference):
		if not self.snapshot.get("deliveries_readable", True):
			return None, False
		for row in self.snapshot.get("deliveries") or []:
			if (
				clean(row.get("dealer")) == clean(self.snapshot.get("dealer"))
				and clean(row.get("dealer_document_reference")) == clean(reference)
				and int(row.get("docstatus") or 0) < 2
			):
				return row, True
		if clean(reference) in set(self.snapshot.get("hidden_delivery_refs") or []):
			return None, False
		if clean(reference) in self.imported_delivery_refs:
			return {
				"name": None,
				"dealer": self.snapshot.get("dealer"),
				"dealer_document_reference": clean(reference),
				"docstatus": 0,
				"simulated": True,
			}, True
		return None, True

	def existing_claim(self, reference):
		if not self.snapshot.get("claims_readable", True):
			return None, False
		for row in self.snapshot.get("claims") or []:
			if (
				clean(row.get("dealer")) == clean(self.snapshot.get("dealer"))
				and clean(row.get("dealer_document_reference")) == clean(reference)
				and int(row.get("docstatus") or 0) < 2
			):
				return row, True
		if clean(reference) in set(self.snapshot.get("hidden_claim_refs") or []):
			return None, False
		if clean(reference) in self.imported_claim_refs:
			return {
				"name": None,
				"dealer": self.snapshot.get("dealer"),
				"dealer_document_reference": clean(reference),
				"docstatus": 0,
				"simulated": True,
			}, True
		return None, True


def _preview_delivery(row, snapshot, memory):
	base = {
		"document_reference": clean(row.get("name")) if isinstance(row, dict) else "",
		"make": "",
		"chassis": "",
		"delivery_date": "",
		"cancelled": False,
		"checks": {
			"make_exists": False,
			"appointment_exists": False,
			"appointment_covers_delivery_date": False,
			"already_imported": False,
			"duplicate_chassis": False,
		},
		"existing_local_document": None,
		"import_status": UNKNOWN,
		"findings": [],
		"recommendations": [],
	}
	try:
		inspect_delivery_row(row)
		mapped = map_delivery(row)
	except PrincipalError as exc:
		base["findings"] = [_finding("invalid_row", str(exc))]
		base["recommendations"] = ["Correct the remote delivery row so it matches the export contract."]
		return base

	base.update(
		{
			"document_reference": mapped["dealer_document_reference"],
			"make": mapped["make"],
			"chassis": mapped["chassis"],
			"delivery_date": mapped["delivery_date"],
			"cancelled": mapped["cancelled"],
		}
	)
	existing, visible = memory.existing_delivery(mapped["dealer_document_reference"])
	if not visible:
		base["import_status"] = UNKNOWN
		base["findings"] = [
			_finding(
				"local_record_hidden",
				"A matching local delivery cannot be confirmed with the current read permissions.",
			)
		]
		return base
	if existing:
		base["existing_local_document"] = None if existing.get("simulated") else existing.get("name")
		base["checks"]["already_imported"] = True

	make_readable = snapshot.get("makes_readable", True)
	appointment_readable = snapshot.get("appointments_readable", True)
	make_exists = bool(mapped["make"]) and mapped["make"] in set(snapshot.get("makes") or [])
	appointments = [
		item
		for item in snapshot.get("appointments") or []
		if clean(item.get("make")) == mapped["make"]
	]
	appointment_exists = bool(appointments)
	covers = False
	if mapped["delivery_date"]:
		try:
			covers = any(
				appointment_covers(item.get("start_date"), item.get("end_date"), mapped["delivery_date"])
				for item in appointments
			)
		except PrincipalError:
			covers = False
	duplicate = bool(mapped["make"] and mapped["chassis"]) and (mapped["make"], mapped["chassis"]) in memory.duplicates
	base["checks"].update(
		{
			"make_exists": make_exists if make_readable else False,
			"appointment_exists": appointment_exists if appointment_readable else False,
			"appointment_covers_delivery_date": covers if appointment_readable else False,
			"duplicate_chassis": duplicate,
		}
	)

	if mapped["cancelled"]:
		if existing:
			base["import_status"] = CANCEL
			base["recommendations"] = ["Pull Export can cancel or drop the existing local delivery."]
			return base
		base["import_status"] = BLOCKED
		base["findings"] = [_finding("cancelled_without_local", "Cancelled AutoDS delivery has no principal report.")]
		return base
	if existing:
		base["import_status"] = ALREADY
		base["recommendations"] = ["Pull Export skips this delivery because it was already imported."]
		if mapped["chassis"]:
			memory.captured.setdefault(mapped["chassis"], []).append(existing)
		return base
	if not make_readable or not appointment_readable or not snapshot.get("deliveries_readable", True):
		base["import_status"] = UNKNOWN
		base["findings"] = [
			_finding("local_record_hidden", "Master data or delivery reads are restricted for this user.")
		]
		return base

	rule_findings = delivery_validation_findings(
		dealer=snapshot.get("dealer"),
		dealer_found=bool(snapshot.get("dealer_found")),
		dealer_status=snapshot.get("dealer_status"),
		make=mapped["make"],
		make_found=make_exists,
		appointed=covers if make_exists else True,
		chassis=mapped["chassis"],
		delivery_date=mapped["delivery_date"],
		source="AutoDS",
		duplicate=duplicate,
	)
	findings = [_finding(code, _delivery_message(code, message)) for code, message in rule_findings]
	if (
		mapped["make"]
		and mapped["delivery_date"]
		and not appointment_exists
		and not any(item["code"] == "missing_dealer_appointment" for item in findings)
	):
		findings.append(
			_finding(
				"missing_dealer_appointment",
				"No Dealer Make Appointment exists for this dealer and Make.",
			)
		)
	elif mapped["make"] and make_exists and appointment_exists and not covers and mapped["delivery_date"]:
		findings = [
			item if item["code"] != "missing_dealer_appointment" else _finding(
				"appointment_date_gap",
				"A Dealer Make Appointment exists but does not cover the delivery date.",
			)
			for item in findings
		]
		if not any(item["code"] == "appointment_date_gap" for item in findings):
			findings.append(
				_finding(
					"appointment_date_gap",
					"A Dealer Make Appointment exists but does not cover the delivery date.",
				)
			)
	base["findings"] = findings
	if findings:
		base["import_status"] = BLOCKED
		base["recommendations"] = _delivery_recommendations(findings)
		return base
	base["import_status"] = READY
	base["recommendations"] = ["This delivery is ready for draft import."]
	memory.imported_delivery_refs.add(mapped["dealer_document_reference"])
	if mapped["chassis"]:
		memory.captured.setdefault(mapped["chassis"], []).append(
			{
				"name": None,
				"dealer": snapshot.get("dealer"),
				"make": mapped["make"],
				"chassis": mapped["chassis"],
				"docstatus": 0,
				"dealer_document_reference": mapped["dealer_document_reference"],
				"simulated": True,
			}
		)
	if mapped["make"] and mapped["chassis"]:
		memory.duplicates.add((mapped["make"], mapped["chassis"]))
	return base


def _preview_claim(row, snapshot, memory, deliveries):
	base = {
		"document_reference": clean(row.get("name")) if isinstance(row, dict) else "",
		"chassis": "",
		"failure_date": "",
		"odometer": None,
		"cancelled": False,
		"checks": {
			"already_imported": False,
			"matching_remote_delivery": False,
			"matching_local_delivery": False,
			"dependency_ready": False,
		},
		"existing_local_document": None,
		"remote_delivery_references": [],
		"local_delivery_references": [],
		"local_delivery_docstatus": None,
		"matching_remote_delivery_ready": False,
		"matching_remote_delivery_blocked": False,
		"import_status": UNKNOWN,
		"findings": [],
		"recommendations": [],
	}
	try:
		inspect_claim_row(row)
		mapped = map_claim(row)
	except PrincipalError as exc:
		base["findings"] = [_finding("invalid_row", str(exc))]
		base["recommendations"] = ["Correct the remote claim row so it matches the export contract."]
		return base

	base.update(
		{
			"document_reference": mapped["dealer_document_reference"],
			"chassis": mapped["chassis"],
			"failure_date": mapped["failure_date"],
			"odometer": mapped["odometer"],
			"cancelled": mapped["cancelled"],
		}
	)
	existing, visible = memory.existing_claim(mapped["dealer_document_reference"])
	if not visible:
		base["import_status"] = UNKNOWN
		base["findings"] = [
			_finding(
				"local_record_hidden",
				"A matching local claim cannot be confirmed with the current read permissions.",
			)
		]
		return base
	if existing:
		base["existing_local_document"] = existing.get("name")
		base["checks"]["already_imported"] = True

	remote_matches = [
		item
		for item in deliveries
		if item.get("chassis") and item.get("chassis") == mapped["chassis"]
	]
	local_matches = [
		item
		for item in memory.captured.get(mapped["chassis"], [])
		if not item.get("simulated") and item.get("name")
	]
	if not snapshot.get("deliveries_readable", True):
		local_matches = []
	base["remote_delivery_references"] = [
		item["document_reference"] for item in remote_matches if item.get("document_reference")
	]
	base["local_delivery_references"] = [item.get("name") for item in local_matches if item.get("name")]
	if local_matches:
		base["local_delivery_docstatus"] = local_matches[0].get("docstatus")
	base["checks"]["matching_remote_delivery"] = bool(remote_matches)
	base["checks"]["matching_local_delivery"] = bool(local_matches)
	extra_findings = []
	if len(remote_matches) > 1:
		extra_findings.append(
			_finding(
				"multiple_delivery_candidates",
				"More than one remote delivery matches this chassis.",
			)
		)

	if mapped["cancelled"]:
		if existing:
			base["import_status"] = CANCEL
			base["recommendations"] = ["Pull Export can cancel or drop the existing local claim."]
			return base
		base["import_status"] = BLOCKED
		base["findings"] = [_finding("cancelled_without_local", "Cancelled AutoDS claim has no principal claim.")]
		return base
	if existing:
		base["import_status"] = ALREADY
		base["recommendations"] = ["Pull Export skips this claim because it was already imported."]
		return base
	if not snapshot.get("claims_readable", True) or not snapshot.get("deliveries_readable", True):
		base["import_status"] = UNKNOWN
		base["findings"] = [
			_finding("local_record_hidden", "Claim or delivery reads are restricted for this user.")
		]
		return base

	captured = bool(memory.captured.get(mapped["chassis"]))
	rule_findings, _warning = claim_validation_findings(
		dealer=snapshot.get("dealer"),
		dealer_found=bool(snapshot.get("dealer_found")),
		dealer_status=snapshot.get("dealer_status"),
		participation=snapshot.get("participation"),
		chassis=mapped["chassis"],
		failure_date=mapped["failure_date"],
		odometer=mapped["odometer"],
		decision="",
		accepted_delivery=captured,
	)
	findings = [_finding(code, message) for code, message in rule_findings]
	ready_remote = [
		item
		for item in remote_matches
		if item.get("import_status") in {READY, ALREADY, READY_AFTER} and not item.get("cancelled")
	]
	blocked_remote = [
		item
		for item in remote_matches
		if item.get("import_status") in {BLOCKED, UNKNOWN} or item.get("cancelled")
	]
	base["matching_remote_delivery_ready"] = bool(ready_remote)
	base["matching_remote_delivery_blocked"] = bool(blocked_remote) and not ready_remote
	base["checks"]["dependency_ready"] = captured

	if findings:
		if any(code == "missing_delivery_dependency" for code, _message in rule_findings):
			findings = [item for item in findings if item["code"] != "missing_delivery_dependency"]
			findings.extend(_claim_dependency_findings(remote_matches, local_matches, blocked_remote, ready_remote))
		base["findings"] = extra_findings + findings
		base["import_status"] = BLOCKED if findings else UNKNOWN
		if any(item["code"] == "invalid_row" for item in findings):
			base["import_status"] = UNKNOWN
		base["recommendations"] = _claim_recommendations(findings)
		return base

	if local_matches or any(item.get("simulated") for item in memory.captured.get(mapped["chassis"], [])):
		if local_matches:
			base["import_status"] = READY
			base["recommendations"] = [
				"A captured local delivery exists. Draft claim import can proceed. Claim submit still needs a submitted delivery."
			]
		else:
			base["import_status"] = READY_AFTER
			base["recommendations"] = [
				"This claim is ready after the matching delivery in the same export is imported."
			]
		base["findings"] = extra_findings
		memory.imported_claim_refs.add(mapped["dealer_document_reference"])
		return base

	base["import_status"] = BLOCKED
	base["findings"] = extra_findings + _claim_dependency_findings(
		remote_matches, local_matches, blocked_remote, ready_remote
	)
	base["recommendations"] = _claim_recommendations(base["findings"])
	return base


def _claim_dependency_findings(remote_matches, local_matches, blocked_remote, ready_remote):
	if local_matches:
		return []
	if blocked_remote and not ready_remote:
		cancelled = any(item.get("cancelled") for item in blocked_remote)
		if cancelled:
			return [_finding("matching_delivery_cancelled", "The matching delivery is cancelled.")]
		return [
			_finding(
				"delivery_dependency_blocked",
				"The matching remote delivery cannot currently be imported.",
			)
		]
	if not remote_matches:
		return [
			_finding(
				"missing_delivery_dependency",
				"No matching remote or local delivery exists for this chassis.",
			)
		]
	return [
		_finding(
			"missing_delivery_dependency",
			"An On AutoDS claim needs an accepted retail delivery.",
		)
	]


def _master_data_gaps(dealer, deliveries, claims, snapshot):
	missing_makes = {}
	missing_appointments = {}
	date_gaps = {}
	missing_deps = []
	for row in deliveries:
		make = clean(row.get("make"))
		ref = clean(row.get("document_reference"))
		day = clean(row.get("delivery_date"))
		codes = {item["code"] for item in row.get("findings") or []}
		if "missing_make" in codes and make:
			bucket = missing_makes.setdefault(
				make,
				{"code": make, "affected_delivery_count": 0, "delivery_references": []},
			)
			bucket["affected_delivery_count"] += 1
			if ref:
				bucket["delivery_references"].append(ref)
		if "missing_dealer_appointment" in codes and make and "missing_make_code" not in codes:
			bucket = missing_appointments.setdefault(
				make,
				{
					"dealer": dealer,
					"make": make,
					"earliest_affected_delivery_date": day,
					"latest_affected_delivery_date": day,
					"affected_delivery_count": 0,
					"delivery_references": [],
				},
			)
			_touch_dates(bucket, day)
			bucket["affected_delivery_count"] += 1
			if ref:
				bucket["delivery_references"].append(ref)
		if "appointment_date_gap" in codes and make:
			bucket = date_gaps.setdefault(
				make,
				{
					"dealer": dealer,
					"make": make,
					"earliest_affected_delivery_date": day,
					"latest_affected_delivery_date": day,
					"affected_delivery_count": 0,
					"delivery_references": [],
				},
			)
			_touch_dates(bucket, day)
			bucket["affected_delivery_count"] += 1
			if ref:
				bucket["delivery_references"].append(ref)
	for row in claims:
		codes = {item["code"] for item in row.get("findings") or []}
		reason = _claim_gap_reason(codes)
		if reason:
			missing_deps.append(
				{
					"claim_reference": row.get("document_reference"),
					"chassis": row.get("chassis"),
					"remote_delivery_references": row.get("remote_delivery_references") or [],
					"reason": reason,
					"recommendation": _claim_gap_recommendation(reason),
				}
			)
	del snapshot
	return {
		"missing_makes": list(missing_makes.values()),
		"missing_appointments": list(missing_appointments.values()),
		"appointment_date_gaps": list(date_gaps.values()),
		"missing_delivery_dependencies": missing_deps,
	}


def _touch_dates(bucket, day):
	if not day:
		return
	earliest = bucket.get("earliest_affected_delivery_date") or day
	latest = bucket.get("latest_affected_delivery_date") or day
	bucket["earliest_affected_delivery_date"] = min(earliest, day)
	bucket["latest_affected_delivery_date"] = max(latest, day)


def _summary(deliveries, claims):
	rows = deliveries + claims
	return {
		"total_rows": len(rows),
		"delivery_count": len(deliveries),
		"claim_count": len(claims),
		"ready_for_import": sum(1 for row in rows if row.get("import_status") == READY),
		"ready_after_dependency": sum(1 for row in rows if row.get("import_status") == READY_AFTER),
		"already_imported": sum(1 for row in rows if row.get("import_status") == ALREADY),
		"ready_for_cancellation": sum(1 for row in rows if row.get("import_status") == CANCEL),
		"blocked_deliveries": sum(1 for row in deliveries if row.get("import_status") == BLOCKED),
		"blocked_claims": sum(1 for row in claims if row.get("import_status") == BLOCKED),
		"invalid_rows": sum(1 for row in rows if row.get("import_status") == UNKNOWN),
	}


def _import_readiness(summary):
	if summary["total_rows"] == 0:
		return "empty"
	if summary["blocked_deliveries"] or summary["blocked_claims"] or summary["invalid_rows"]:
		return "blocked"
	if summary["ready_after_dependency"]:
		return "ready_after_dependency"
	return "ready"


def _empty_summary():
	return {
		"total_rows": 0,
		"delivery_count": 0,
		"claim_count": 0,
		"ready_for_import": 0,
		"ready_after_dependency": 0,
		"already_imported": 0,
		"ready_for_cancellation": 0,
		"blocked_deliveries": 0,
		"blocked_claims": 0,
		"invalid_rows": 0,
	}


def _empty_gaps():
	return {
		"missing_makes": [],
		"missing_appointments": [],
		"appointment_date_gaps": [],
		"missing_delivery_dependencies": [],
	}


def _finding(code, message):
	return {"code": code, "message": message}


def _delivery_message(code, message):
	if code == "missing_make":
		return "The Make does not exist on the Principal site."
	return message


def _delivery_recommendations(findings):
	codes = {item["code"] for item in findings}
	notes = []
	if "missing_make" in codes or "missing_make_code" in codes:
		notes.append("Create the missing Make with the same code AutoDS uses, after confirming the code.")
	if "missing_dealer_appointment" in codes or "appointment_date_gap" in codes:
		notes.append(APPOINTMENT_NOTE)
	if "duplicate_chassis" in codes:
		notes.append("Review the existing Retail Delivery Report for this Make and chassis.")
	return notes or ["Correct the blocking delivery findings, then preview again."]


def _claim_gap_reason(codes):
	for code in (
		"delivery_dependency_blocked",
		"matching_delivery_cancelled",
		"missing_delivery_dependency",
		"multiple_delivery_candidates",
	):
		if code in codes:
			return code
	return ""


def _claim_gap_recommendation(reason):
	return {
		"delivery_dependency_blocked": (
			"Resolve the matching delivery blockers first. That may unblock this claim."
		),
		"matching_delivery_cancelled": "A cancelled delivery is not an available claim dependency.",
		"missing_delivery_dependency": (
			"The matching delivery is absent from this export and from readable local records."
		),
		"multiple_delivery_candidates": (
			"Review the matching remote deliveries for this chassis before import."
		),
	}.get(reason, "Correct the blocking claim findings, then preview again.")


def _claim_recommendations(findings):
	codes = {item["code"] for item in findings}
	notes = []
	if "delivery_dependency_blocked" in codes:
		notes.append("Resolve the matching delivery blockers first. That may unblock this claim.")
	if "missing_delivery_dependency" in codes:
		notes.append("The matching delivery is absent from this export and from readable local records.")
	if "matching_delivery_cancelled" in codes:
		notes.append("A cancelled delivery is not an available claim dependency.")
	return notes or ["Correct the blocking claim findings, then preview again."]


def _classify_remote_error(exc, *, login):
	message = str(exc)
	category = getattr(exc, "category", "")
	lowered = message.lower()
	if category == "timeout":
		return (
			"network_timeout",
			message,
			"Retry after the dealer site responds. Confirm HTTPS reachability and the request deadline.",
		)
	if category == "oversized":
		return (
			"oversized_export",
			message,
			"The remote export is larger than the connector allows.",
		)
	if category in {"auth"} or "authentication" in lowered or "login failed" in lowered:
		return (
			"authentication_failure",
			message or "AutoDS authentication failed.",
			"Confirm the AutoDS API Key and API Secret, then save the Dealer Connection.",
		)
	if category == "authorization" or "not permitted" in lowered:
		return (
			"permission_denied",
			message,
			"Grant the AutoDS API user permission to read the export.",
		)
	if category == "json" or "not json" in lowered or "json object" in lowered:
		return (
			"invalid_response",
			message,
			"Confirm the dealer site returns a JSON export.",
		)
	if category == "redirect":
		return (
			"network_failure",
			message,
			"Use the dealer HTTPS site address that does not redirect to another host.",
		)
	if login:
		return (
			"authentication_failure" if category in {"status", "auth"} else "network_failure",
			message,
			"Confirm credentials, HTTPS, and network path to the dealer site.",
		)
	if category == "status":
		return (
			"invalid_response",
			message,
			"Confirm the dealer export endpoint is available to the AutoDS API user.",
		)
	return (
		"network_failure",
		message,
		"Confirm the AutoDS URL, TLS certificate, and network path to the dealer site.",
	)


def _now():
	return datetime.now(timezone.utc).replace(microsecond=0).isoformat()
