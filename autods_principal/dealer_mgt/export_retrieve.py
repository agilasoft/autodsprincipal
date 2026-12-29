# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Read-only AutoDS export retrieval. This module does not persist records."""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import datetime, timezone

from autods_principal.autods_contract import (
	BLOCKED_EXPORT_FIELDS,
	inspect_export_payload,
	require_autods_dealer,
)
from autods_principal.autods_remote import (
	fetch_export,
	fetch_export_diagnostics,
	logged_user,
	require_https_url,
)
from autods_principal.rules import PrincipalError, clean, credentials_bound_to

HASH_ALGORITHM = "SHA-256"
HASH_NOTE = (
	"Matching hashes mean the retrieved export payload is stable. "
	"They do not mean importer idempotency."
)
RETRIEVE_NOTE = (
	"This retrieval does not import rows, map delivery or claim values, "
	"or change local or remote records."
)
DIAGNOSTICS_NOTE = (
	"Diagnostics are optional. A diagnostics failure does not change "
	"Retrieve Remote Export. Counts are taken from the remote payload."
)
ENVELOPE_FIELDS = ("site_identifier", "dealer", "deliveries", "claims")
DIAGNOSTIC_ENVELOPE_FIELDS = (
	"site_identifier",
	"dealer",
	"exported_delivery_count",
	"exported_claim_count",
	"skipped_delivery_count",
	"skipped_claim_count",
	"exported_count",
	"skipped_count",
	"deliveries",
	"claims",
)
DIAGNOSTIC_ROW_FIELDS = (
	"document_type",
	"name",
	"docstatus",
	"eligible",
	"company",
	"vehicle_make",
	"category",
	"reason",
)
DIAGNOSTIC_COUNT_FIELDS = (
	"exported_delivery_count",
	"exported_claim_count",
	"skipped_delivery_count",
	"skipped_claim_count",
	"exported_count",
	"skipped_count",
)
CREDENTIAL_FIELDS = {
	"api_key",
	"api_secret",
	"authorization",
	"password",
	"secret",
	"token",
}


def retrieve_remote_export(
	connection,
	*,
	dealer,
	site_identifier,
	dealer_code,
	participation="On AutoDS",
	enabled=True,
	opener=None,
	transport=None,
	retrieved_at=None,
):
	"""Authenticate, fetch the fixed export, and return the permitted source payload."""
	secrets = (connection.get("api_key") or "", connection.get("api_secret") or "")
	remote_url = clean(connection.get("autods_url"))
	dealer_name = clean(dealer)
	site = clean(site_identifier)
	code = clean(dealer_code or dealer_name)

	def finish(status, **extra):
		result = {
			"status": status,
			"retrieved_at": retrieved_at or _now(),
			"dealer": dealer_name,
			"remote_url": remote_url,
			"site_identifier": extra.pop("site_identifier", site),
			"dealer_code": extra.pop("dealer_code", code),
			"payload": extra.pop("payload", None),
			"summary": extra.pop(
				"summary",
				{"delivery_count": 0, "claim_count": 0, "total_rows": 0},
			),
			"delivery_count": extra.pop("delivery_count", 0),
			"claim_count": extra.pop("claim_count", 0),
			"payload_hash": extra.pop("payload_hash", ""),
			"validation": extra.pop(
				"validation",
				{
					"site_matches": False,
					"dealer_matches": False,
					"contract_valid": False,
					"duplicate_references": [],
					"draft_rows": [],
				},
			),
			"hash_algorithm": HASH_ALGORITHM,
			"hash_note": HASH_NOTE,
			"guarantee": RETRIEVE_NOTE,
			"findings": extra.pop("findings", []),
			"recommendations": extra.pop("recommendations", []),
		}
		result.update(extra)
		return _redact_wrapper(result, secrets)

	def fail(code_name, message, recommendation):
		return finish(
			"failed",
			findings=[{"code": code_name, "message": message, "recommendation": recommendation}],
			recommendations=[recommendation] if recommendation else [],
		)

	if not enabled:
		return fail(
			"disabled_connection",
			"The Dealer Connection is not enabled.",
			"Enable the Dealer Connection, then run Retrieve Remote Export again.",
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
		require_autods_dealer(participation=participation, site_identifier=site)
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
		source = _permitted_export(payload, dealer_site=site, dealer_code=code, secrets=secrets)
	except PrincipalError as exc:
		message = str(exc)
		code_name = (
			"dealer_identity_mismatch"
			if "does not match" in message.lower()
			else "prohibited_field"
			if "does not accept" in message.lower() or "credential" in message.lower()
			else "invalid_export_contract"
		)
		return fail(
			code_name,
			message,
			"Confirm the remote export contract and that Site Identifier matches this Network Dealer.",
		)

	summary = _export_summary(source)
	return finish(
		"success",
		site_identifier=source.get("site_identifier") or site,
		dealer_code=clean(source.get("dealer")) or code,
		payload=source,
		summary=summary,
		delivery_count=summary["delivery_count"],
		claim_count=summary["claim_count"],
		payload_hash=payload_hash(source),
		validation=_export_validation(source, dealer_site=site, dealer_code=code),
	)


def retrieve_remote_export_diagnostics(
	connection,
	*,
	dealer,
	site_identifier,
	dealer_code,
	participation="On AutoDS",
	enabled=True,
	opener=None,
	transport=None,
	retrieved_at=None,
):
	"""Fetch AutoDS export diagnostics. This does not invent counts."""
	secrets = (connection.get("api_key") or "", connection.get("api_secret") or "")
	remote_url = clean(connection.get("autods_url"))
	dealer_name = clean(dealer)
	site = clean(site_identifier)
	code = clean(dealer_code or dealer_name)

	def finish(status, **extra):
		result = {
			"status": status,
			"retrieved_at": retrieved_at or _now(),
			"dealer": dealer_name,
			"remote_url": remote_url,
			"site_identifier": extra.pop("site_identifier", site),
			"dealer_code": extra.pop("dealer_code", code),
			"payload": extra.pop("payload", None),
			"payload_hash": extra.pop("payload_hash", ""),
			"hash_algorithm": HASH_ALGORITHM,
			"hash_note": HASH_NOTE,
			"guarantee": DIAGNOSTICS_NOTE,
			"findings": extra.pop("findings", []),
			"recommendations": extra.pop("recommendations", []),
		}
		result.update(extra)
		return _redact_wrapper(result, secrets)

	def fail(code_name, message, recommendation):
		return finish(
			"failed",
			findings=[{"code": code_name, "message": message, "recommendation": recommendation}],
			recommendations=[recommendation] if recommendation else [],
		)

	if not enabled:
		return fail(
			"disabled_connection",
			"The Dealer Connection is not enabled.",
			"Enable the Dealer Connection, then run Retrieve Remote Export Diagnostics again.",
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
		require_autods_dealer(participation=participation, site_identifier=site)
	except PrincipalError as exc:
		return fail("invalid_export_contract", str(exc), "Use an On AutoDS dealer with a Site Identifier.")

	bound = dict(connection)
	bound["autods_url"] = remote_url
	try:
		logged_user(bound, opener=opener, transport=transport, classify_http=True)
	except PrincipalError as exc:
		return fail(*_classify_remote_error(exc, login=True, diagnostics=True))
	try:
		payload = fetch_export_diagnostics(bound, opener=opener, transport=transport, classify_http=True)
	except PrincipalError as exc:
		return fail(*_classify_remote_error(exc, login=False, diagnostics=True))

	try:
		source = _permitted_diagnostics(payload, dealer_site=site, dealer_code=code, secrets=secrets)
	except PrincipalError as exc:
		message = str(exc)
		code_name = (
			"dealer_identity_mismatch"
			if "does not match" in message.lower()
			else "prohibited_field"
			if "does not accept" in message.lower() or "credential" in message.lower()
			else "invalid_export_contract"
		)
		return fail(
			code_name,
			message,
			"Confirm the remote diagnostics contract. Counts must come from AutoDS.",
		)

	return finish(
		"success",
		site_identifier=source.get("site_identifier") or site,
		dealer_code=clean(source.get("dealer")) or code,
		payload=source,
		payload_hash=payload_hash(source),
	)


def _export_summary(payload):
	deliveries = payload.get("deliveries") or []
	claims = payload.get("claims") or []
	delivery_count = len(deliveries)
	claim_count = len(claims)
	return {
		"delivery_count": delivery_count,
		"claim_count": claim_count,
		"total_rows": delivery_count + claim_count,
	}


def _export_validation(payload, *, dealer_site, dealer_code):
	return {
		"site_matches": clean(payload.get("site_identifier")) == clean(dealer_site),
		"dealer_matches": clean(payload.get("dealer")) == clean(dealer_code),
		"contract_valid": True,
		"duplicate_references": _duplicate_references(payload),
		"draft_rows": _draft_rows(payload),
	}


def _duplicate_references(payload):
	found = []
	seen = set()
	for label in ("deliveries", "claims"):
		counts = {}
		for row in payload.get(label) or []:
			name = clean((row or {}).get("name"))
			if not name:
				continue
			counts[name] = counts.get(name, 0) + 1
		for name, count in counts.items():
			if count > 1 and name not in seen:
				found.append(name)
				seen.add(name)
	return found


def _draft_rows(payload):
	rows = []
	for label, kind in (("deliveries", "delivery"), ("claims", "claim")):
		for row in payload.get(label) or []:
			if not isinstance(row, dict):
				continue
			try:
				status = int(row.get("docstatus"))
			except (TypeError, ValueError):
				continue
			if status == 0:
				rows.append({"kind": kind, "name": clean(row.get("name")), "docstatus": 0})
	return rows


def payload_hash(payload):
	"""SHA-256 of a normalized in-memory copy. The returned payload is not reordered."""
	normalized = _normalize_for_hash(copy.deepcopy(payload))
	encoded = json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
	return hashlib.sha256(encoded).hexdigest()


def _permitted_export(payload, *, dealer_site, dealer_code, secrets):
	if not isinstance(payload, dict):
		raise PrincipalError("The AutoDS export must be a JSON object.")
	_reject_unknown_keys(payload, ENVELOPE_FIELDS, "export")
	_reject_secrets(payload, secrets)
	inspect_export_payload(payload, dealer_site=dealer_site, allow_empty=True)
	remote_dealer = clean(payload.get("dealer"))
	if remote_dealer and dealer_code and remote_dealer != clean(dealer_code):
		raise PrincipalError("The export dealer code does not match this dealer.")
	return copy.deepcopy(payload)


def _permitted_diagnostics(payload, *, dealer_site, dealer_code, secrets):
	if not isinstance(payload, dict):
		raise PrincipalError("The AutoDS export diagnostics must be a JSON object.")
	_reject_unknown_keys(payload, DIAGNOSTIC_ENVELOPE_FIELDS, "diagnostics")
	_reject_secrets(payload, secrets)
	site = clean(payload.get("site_identifier"))
	expected = clean(dealer_site)
	if not expected:
		raise PrincipalError("An On AutoDS dealer needs a site identifier.")
	if site != expected:
		raise PrincipalError("The export site identifier does not match this dealer.")
	remote_dealer = clean(payload.get("dealer"))
	if remote_dealer and dealer_code and remote_dealer != clean(dealer_code):
		raise PrincipalError("The export dealer code does not match this dealer.")
	for field in DIAGNOSTIC_COUNT_FIELDS:
		if field not in payload:
			raise PrincipalError("The AutoDS export diagnostics are missing " + field + ".")
		value = payload.get(field)
		if isinstance(value, bool) or not isinstance(value, int) or value < 0:
			raise PrincipalError("The AutoDS export diagnostics count " + field + " is not valid.")
	for label in ("deliveries", "claims"):
		rows = payload.get(label)
		if not isinstance(rows, list):
			raise PrincipalError("Diagnostics " + label + " must be a list.")
		for row in rows:
			_inspect_diagnostic_row(row)
	return copy.deepcopy(payload)


def _inspect_diagnostic_row(row):
	if not isinstance(row, dict):
		raise PrincipalError("Diagnostics rows must be objects.")
	keys = [clean(key).lower() for key in row]
	blocked = [key for key in keys if key in BLOCKED_EXPORT_FIELDS or key in CREDENTIAL_FIELDS]
	if blocked:
		raise PrincipalError(
			"The AutoDS export contains a field this module does not accept: " + ", ".join(blocked) + "."
		)
	unknown = [clean(key) for key in row if clean(key).lower() not in DIAGNOSTIC_ROW_FIELDS]
	if unknown:
		raise PrincipalError(
			"The AutoDS export contains a field outside the contract: " + ", ".join(unknown) + "."
		)
	if not clean(row.get("name")):
		raise PrincipalError("Diagnostics rows need the dealer document name.")


def _reject_unknown_keys(payload, allowed, label):
	unknown = [clean(key) for key in payload if clean(key) not in allowed]
	if unknown:
		raise PrincipalError(
			"The AutoDS " + label + " contains a field outside the contract: " + ", ".join(unknown) + "."
		)
	blocked = [
		clean(key)
		for key in payload
		if clean(key).lower() in BLOCKED_EXPORT_FIELDS or clean(key).lower() in CREDENTIAL_FIELDS
	]
	if blocked:
		raise PrincipalError(
			"The AutoDS export contains a field this module does not accept: " + ", ".join(blocked) + "."
		)


def _reject_secrets(value, secrets):
	tokens = [str(secret) for secret in secrets or () if secret]
	if isinstance(value, dict):
		for key, item in value.items():
			name = clean(key).lower()
			if name in CREDENTIAL_FIELDS or name in BLOCKED_EXPORT_FIELDS:
				raise PrincipalError(
					"The AutoDS export contains a field this module does not accept: " + name + "."
				)
			_reject_secrets(item, secrets)
		return
	if isinstance(value, list):
		for item in value:
			_reject_secrets(item, secrets)
		return
	if isinstance(value, str):
		for token in tokens:
			if token and token in value:
				raise PrincipalError("The AutoDS export contains a stored credential value.")


def _normalize_for_hash(value):
	if isinstance(value, dict):
		return {str(key): _normalize_for_hash(value[key]) for key in sorted(value, key=lambda item: str(item))}
	if isinstance(value, list):
		return [_normalize_for_hash(item) for item in value]
	return value


def _redact_wrapper(result, secrets):
	"""Redact secrets in status fields. Do not rewrite the returned source payload."""
	cleaned = {}
	for key, item in result.items():
		if key == "payload":
			cleaned[key] = item
		else:
			cleaned[key] = _redact_value(item, secrets)
	return cleaned


def _redact_value(value, secrets):
	if isinstance(value, dict):
		cleaned = {}
		for key, item in value.items():
			name = str(key).lower()
			if name in CREDENTIAL_FIELDS:
				cleaned[key] = "[redacted]"
			else:
				cleaned[key] = _redact_value(item, secrets)
		return cleaned
	if isinstance(value, list):
		return [_redact_value(item, secrets) for item in value]
	if isinstance(value, str):
		message = value
		for secret in secrets or ():
			token = str(secret or "")
			if token:
				message = message.replace(token, "[redacted]")
		return message
	return value


def _classify_remote_error(exc, *, login, diagnostics=False):
	message = str(exc)
	category = getattr(exc, "category", "")
	lowered = message.lower()
	target = "diagnostics" if diagnostics else "export"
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
			"The remote " + target + " is larger than the connector allows.",
		)
	if category in {"auth"} or "authentication" in lowered or "login failed" in lowered:
		return (
			"authentication_failure",
			message or "AutoDS authentication failed.",
			"Confirm the AutoDS API Key and API Secret, then save the Dealer Connection.",
		)
	if category == "authorization" or "not permitted" in lowered or "system manager" in lowered:
		recommendation = (
			"Grant the AutoDS API user System Manager only if diagnostics are required. Retrieve Remote Export does not need that role."
			if diagnostics
			else "Grant the AutoDS API user permission to read the export."
		)
		return ("permission_denied", message, recommendation)
	if category == "json" or "not json" in lowered or "json object" in lowered:
		return (
			"invalid_response",
			message,
			"Confirm the dealer site returns a JSON " + target + ".",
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
			"Confirm the dealer " + target + " endpoint is available to the AutoDS API user.",
		)
	return (
		"network_failure",
		message,
		"Confirm the AutoDS URL, TLS certificate, and network path to the dealer site.",
	)


def _now():
	return datetime.now(timezone.utc).replace(microsecond=0).isoformat()
