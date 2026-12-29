# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""First-slice rules. This module does not import Frappe."""

import ipaddress
import re
from datetime import date, datetime
from urllib.parse import urlparse

DRAFT = "Draft"
SUBMITTED = "Submitted"
ON_AUTODS = "On AutoDS"
OFF_AUTODS = "Off AutoDS"
ACTIVE = "Active"
SUSPENDED = "Suspended"
ENDED = "Ended"
NOT_TESTED = "Not Tested"
CONNECTED = "Connected"
FAILED = "Failed"
LEGACY_NOT_TESTED = "Not Tested (Authenticated)"
CONNECTION_STATUSES = (NOT_TESTED, CONNECTED, FAILED)
INTEGRATION_ROLES = {"System Manager", "Principal Administrator"}
PASSWORD_UNCHANGED = "unchanged"
PASSWORD_REPLACED = "replaced"
PASSWORD_REMOVED = "removed"
FAILURE_CATEGORIES = (
	"dns",
	"tls",
	"timeout",
	"destination",
	"framing",
	"oversized",
	"incomplete",
	"encoding",
	"json",
	"auth",
	"status",
	"redirect",
	"company_mapping",
	"configuration",
	"authorization",
	"stale",
)
SOURCES = ("AutoDS", "Manual", "File")
HOST_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
DECISIONS = ("", "Accepted", "Partial", "Rejected")
CAMPAIGN_KINDS = ("Recall", "Bulletin")
UNIT_STATUSES = ("Open", "Claimed")
BLOCKED_COLUMNS = {
	"amount",
	"incentive",
	"holdback",
	"customer",
	"customer_name",
	"phone",
	"mobile",
	"email",
	"address",
	"plate",
	"plate_no",
}


class PrincipalError(Exception):
	"""A principal-network record cannot be saved as given."""

	def __init__(self, message, category="configuration", reason_code=""):
		super().__init__(message)
		self.category = category if category in FAILURE_CATEGORIES else "configuration"
		self.reason_code = reason_code or ""


def clean(value):
	if value is None:
		return ""
	return str(value).strip()


def evaluate_make(*, code, description):
	if not clean(code):
		raise PrincipalError("Make code is required.")
	return clean(code), clean(description)


def evaluate_dealer(*, dealer_code, legal_name, participation, status, site_identifier):
	code = clean(dealer_code)
	name = clean(legal_name)
	part = clean(participation)
	state = clean(status) or ACTIVE
	site = clean(site_identifier)
	if not code:
		raise PrincipalError("Dealer code is required.")
	if not name:
		raise PrincipalError("Legal name is required.")
	if part not in (ON_AUTODS, OFF_AUTODS):
		raise PrincipalError("Participation must be On AutoDS or Off AutoDS.")
	if state not in (ACTIVE, SUSPENDED, ENDED):
		raise PrincipalError("Status must be Active, Suspended, or Ended.")
	if part == ON_AUTODS and not site:
		raise PrincipalError("An On AutoDS dealer needs a site identifier.")
	if part == OFF_AUTODS and site:
		raise PrincipalError("An Off AutoDS dealer stores no site identifier.")
	if part == ON_AUTODS:
		site = normalize_site_host(site)
	return {
		"dealer_code": code,
		"legal_name": name,
		"participation": part,
		"status": state,
		"site_identifier": site,
		"api_base_url": derive_api_base_url(site) if part == ON_AUTODS else "",
	}


def normalize_site_host(site_identifier):
	"""Return a lowercase hostname. Reject protocol, port, path, credentials, query, and fragment."""
	text = clean(site_identifier)
	if not text:
		raise PrincipalError("An On AutoDS dealer needs a site identifier.")
	lowered = text.lower()
	if "://" in lowered or lowered.startswith("http:") or lowered.startswith("https:"):
		raise PrincipalError("Site identifier must be a hostname, not a URL.")
	if any(mark in text for mark in ("/", "?", "#", "@", "\\", " ")):
		raise PrincipalError(
			"Site identifier must be a hostname with no path, query, fragment, or credentials."
		)
	if ":" in text:
		raise PrincipalError("Site identifier must be a hostname with no port.")
	parsed = urlparse("//" + text)
	if parsed.username or parsed.password or parsed.port or parsed.path or parsed.query or parsed.fragment:
		raise PrincipalError(
			"Site identifier must be a hostname with no path, query, fragment, credentials, or port."
		)
	host = (parsed.hostname or "").rstrip(".").lower()
	if not host:
		raise PrincipalError("Site identifier must be a hostname.")
	try:
		ipaddress.ip_address(host)
	except ValueError:
		pass
	else:
		raise PrincipalError("Site identifier must be a hostname, not an IP address.")
	labels = host.split(".")
	if len(host) > 253 or any(not HOST_LABEL.match(label) for label in labels):
		raise PrincipalError("Site identifier must be a valid hostname.")
	return host


def derive_api_base_url(site_identifier):
	host = normalize_site_host(site_identifier)
	return f"https://{host}"


def is_dummy_password(value):
	"""Match Frappe Document.is_dummy_password: every character is '*'."""
	if value is None:
		return False
	text = str(value)
	return bool(text) and "".join(set(text)) == "*"


def password_save_action(value, previously_present):
	"""Classify a Password field using Frappe's save lifecycle.

	Unchanged fields arrive as a dummy mask. A replacement is any non-dummy
	non-empty value. An empty value removes a stored secret.
	"""
	if value is None or value == "":
		return PASSWORD_REMOVED if previously_present else PASSWORD_UNCHANGED
	if is_dummy_password(value):
		return PASSWORD_UNCHANGED
	return PASSWORD_REPLACED


def credentials_bound_to(destination, stored_destination):
	current = clean(destination)
	bound = clean(stored_destination)
	return bool(current) and bool(bound) and current == bound


def next_credential_destination(
	*,
	current_endpoint,
	previous_endpoint="",
	previous_destination="",
	key_action=PASSWORD_UNCHANGED,
	secret_action=PASSWORD_UNCHANGED,
	key_present=False,
	secret_present=False,
):
	"""Return the destination these credentials are authorized for.

	Rotating one credential is allowed only while the pair is already bound to
	the current endpoint. Changing the endpoint requires both credentials to be
	re-entered. A missing stored destination is left empty.
	"""
	current = clean(current_endpoint)
	previous_endpoint = clean(previous_endpoint)
	previous_destination = clean(previous_destination)
	if not key_present or not secret_present:
		return ""
	both_replaced = key_action == PASSWORD_REPLACED and secret_action == PASSWORD_REPLACED
	any_replaced = key_action == PASSWORD_REPLACED or secret_action == PASSWORD_REPLACED
	endpoint_changed = bool(previous_endpoint) and previous_endpoint != current
	if not previous_endpoint or endpoint_changed:
		if both_replaced and current:
			return current
		return previous_destination
	if any_replaced:
		if previous_destination == current or both_replaced:
			return current
		return previous_destination
	return previous_destination


def company_map_key(rows):
	pairs = []
	for row in rows or ():
		if isinstance(row, dict):
			company = clean(row.get("remote_company"))
			site = clean(row.get("site_identifier"))
		else:
			company = clean(getattr(row, "remote_company", ""))
			site = clean(getattr(row, "site_identifier", ""))
		if company:
			pairs.append((company, site))
	return tuple(sorted(pairs))


def evaluate_dealer_connection(
	*,
	participation,
	status,
	site_identifier,
	enable_integration,
	has_api_key,
	has_api_secret,
	connection_status,
	company_map,
	previous=None,
	credentials_changed=False,
	credential_destination="",
):
	part = clean(participation)
	state = clean(status) or ACTIVE
	enabled = 1 if enable_integration in (1, "1", True) else 0
	current_status = clean(connection_status) or NOT_TESTED
	if current_status == LEGACY_NOT_TESTED:
		current_status = NOT_TESTED
	if current_status not in CONNECTION_STATUSES:
		current_status = NOT_TESTED
	site = clean(site_identifier)
	api_base_url = derive_api_base_url(site) if part == ON_AUTODS and site else ""
	maps = company_map_key(company_map)
	for company, map_site in maps:
		if not company:
			raise PrincipalError("Each company map row needs a remote company.")
		if map_site:
			map_host = normalize_site_host(map_site)
			if part == ON_AUTODS and site and map_host != normalize_site_host(site):
				raise PrincipalError("A company map site identifier must match the dealer endpoint.")
	bound = credentials_bound_to(site, credential_destination) if part == ON_AUTODS and site else False
	if previous:
		prev_site = clean(previous.get("site_identifier"))
		prev_part = clean(previous.get("participation"))
		prev_state = clean(previous.get("status")) or ACTIVE
		prev_maps = previous.get("company_map")
		if prev_maps is not None and not isinstance(prev_maps, tuple):
			prev_maps = company_map_key(prev_maps)
		site_changed = False
		if part == ON_AUTODS and site and prev_site:
			site_changed = normalize_site_host(prev_site) != normalize_site_host(site)
		elif prev_site != site:
			site_changed = True
		config_changed = (
			credentials_changed
			or site_changed
			or (prev_maps is not None and prev_maps != maps)
			or (prev_part and prev_part != part)
			or (prev_state != state)
		)
		if config_changed:
			current_status = NOT_TESTED
			enabled = 0
	cannot_enable = part != ON_AUTODS or state in (SUSPENDED, ENDED)
	if cannot_enable:
		if (
			enable_integration in (1, "1", True)
			and previous
			and previous.get("enable_integration") in (1, "1", True)
		):
			enabled = 0
		elif enable_integration in (1, "1", True):
			raise PrincipalError("Only an Active On AutoDS dealer can enable integration.")
		else:
			enabled = 0
	if enabled:
		if not has_api_key or not has_api_secret:
			raise PrincipalError("Enabling integration requires an API key and an API secret.")
		if not bound:
			raise PrincipalError(
				"Enabling integration requires credentials authorized for the current endpoint."
			)
		if not maps:
			raise PrincipalError("Enabling integration requires a verified Company Map entry.")
		if current_status != CONNECTED:
			raise PrincipalError("Enabling integration requires a successful current connection test.")
	return {
		"api_base_url": api_base_url,
		"enable_integration": enabled,
		"connection_status": current_status,
	}


def require_active_dealer(status):
	if clean(status) != ACTIVE:
		raise PrincipalError("A Suspended or Ended dealer cannot receive a new fact.")


def evaluate_appointment(*, dealer, dealer_found, make, make_found, start_date, end_date, duplicate=False):
	if not clean(dealer):
		raise PrincipalError("Dealer is required.")
	if not dealer_found:
		raise PrincipalError("Dealer was not found.")
	if not clean(make):
		raise PrincipalError("Make is required.")
	if not make_found:
		raise PrincipalError("Make was not found.")
	start = _as_date(start_date, "Start date")
	end = _as_date(end_date, "End date")
	if start and end and end < start:
		raise PrincipalError("End date cannot be before start date.")
	if duplicate:
		raise PrincipalError("This dealer is already appointed for that make.")


def appointment_is_duplicate(*, existing_name, current_name, is_new):
	"""A new row is a duplicate when that dealer and make already have a name.

	Naming runs before validate, so a new appointment already carries the same
	name as the existing row. Comparing names alone misses that duplicate.
	"""
	existing = clean(existing_name)
	if not existing:
		return False
	if is_new:
		return True
	return existing != clean(current_name)


def appointment_covers(start_date, end_date, on_date):
	day = _as_date(on_date, "Date")
	start = _as_date(start_date, "Start date")
	end = _as_date(end_date, "End date")
	if day is None:
		return False
	if start and day < start:
		return False
	if end and day > end:
		return False
	return True


def evaluate_target(
	*,
	dealer,
	dealer_found,
	dealer_status,
	make,
	make_found,
	appointed,
	period_start,
	period_end,
	quantity,
	status,
	docstatus,
	submitting,
):
	_require_dealer_make(dealer, dealer_found, dealer_status, make, make_found, appointed)
	start = _as_date(period_start, "Period start")
	end = _as_date(period_end, "Period end")
	if not start or not end:
		raise PrincipalError("Target period start and end are required.")
	if end < start:
		raise PrincipalError("Period end cannot be before period start.")
	_check_quantity(quantity)
	return _status(status, docstatus, submitting)


def delivery_validation_findings(
	*,
	dealer,
	dealer_found,
	dealer_status,
	make,
	make_found,
	appointed,
	chassis,
	delivery_date,
	source,
	duplicate,
):
	"""Return every independent delivery import finding, in evaluate_delivery order.

	Secondary checks are omitted when the source field they depend on is missing
	or invalid. evaluate_delivery() raises the first of these findings.
	"""
	findings = []
	if not clean(dealer):
		findings.append(("missing_dealer", "Dealer is required."))
	elif not dealer_found:
		findings.append(("dealer_not_found", "Dealer was not found."))
	elif clean(dealer_status) != ACTIVE:
		findings.append(("dealer_inactive", "A Suspended or Ended dealer cannot receive a new fact."))
	make_ok = bool(clean(make))
	if not make_ok:
		findings.append(("missing_make_code", "Make is required."))
	elif not make_found:
		findings.append(("missing_make", "Make was not found."))
	elif not appointed:
		findings.append(("missing_dealer_appointment", "The dealer is not appointed for that make."))
	chassis_ok = bool(clean(chassis))
	if not chassis_ok:
		findings.append(("missing_chassis", "Chassis is required."))
	date_ok = False
	try:
		date_ok = bool(_as_date(delivery_date, "Delivery date"))
		if not date_ok:
			findings.append(("missing_delivery_date", "Delivery date is required."))
	except PrincipalError as exc:
		findings.append(("invalid_delivery_date", str(exc)))
	if clean(source) not in SOURCES:
		findings.append(("invalid_source", "Source must be AutoDS, Manual, or File."))
	if duplicate and make_ok and chassis_ok:
		findings.append(("duplicate_chassis", "This chassis is already reported for that make."))
	del date_ok
	return findings


def evaluate_delivery(
	*,
	dealer,
	dealer_found,
	dealer_status,
	make,
	make_found,
	appointed,
	chassis,
	delivery_date,
	source,
	duplicate,
	status,
	docstatus,
	submitting,
):
	findings = delivery_validation_findings(
		dealer=dealer,
		dealer_found=dealer_found,
		dealer_status=dealer_status,
		make=make,
		make_found=make_found,
		appointed=appointed,
		chassis=chassis,
		delivery_date=delivery_date,
		source=source,
		duplicate=duplicate,
	)
	if findings:
		raise PrincipalError(findings[0][1])
	return _status(status, docstatus, submitting)


def claim_validation_findings(
	*,
	dealer,
	dealer_found,
	dealer_status,
	participation,
	chassis,
	failure_date,
	odometer,
	decision,
	accepted_delivery,
):
	"""Return every independent claim import finding, in evaluate_claim order.

	evaluate_claim() raises the first of these findings. A missing delivery is
	included only when chassis is present, matching the import check order.
	"""
	findings = []
	if not clean(dealer):
		findings.append(("missing_dealer", "Dealer is required."))
	elif not dealer_found:
		findings.append(("dealer_not_found", "Dealer was not found."))
	elif clean(dealer_status) != ACTIVE:
		findings.append(("dealer_inactive", "A Suspended or Ended dealer cannot receive a new fact."))
	chassis_ok = bool(clean(chassis))
	if not chassis_ok:
		findings.append(("missing_chassis", "Chassis is required."))
	try:
		if not _as_date(failure_date, "Failure date"):
			findings.append(("missing_failure_date", "Failure date is required."))
	except PrincipalError as exc:
		findings.append(("invalid_failure_date", str(exc)))
	try:
		_check_odometer(odometer)
	except PrincipalError as exc:
		findings.append(("invalid_odometer", str(exc)))
	if clean(decision) not in DECISIONS:
		findings.append(("invalid_decision", "Decision must be blank, Accepted, Partial, or Rejected."))
	warning = 0
	if chassis_ok and not accepted_delivery:
		if clean(participation) == ON_AUTODS:
			findings.append(
				("missing_delivery_dependency", "An On AutoDS claim needs an accepted retail delivery.")
			)
		else:
			warning = 1
	return findings, warning


def evaluate_claim(
	*,
	dealer,
	dealer_found,
	dealer_status,
	participation,
	chassis,
	failure_date,
	odometer,
	decision,
	accepted_delivery,
	status,
	docstatus,
	submitting,
):
	findings, warning = claim_validation_findings(
		dealer=dealer,
		dealer_found=dealer_found,
		dealer_status=dealer_status,
		participation=participation,
		chassis=chassis,
		failure_date=failure_date,
		odometer=odometer,
		decision=decision,
		accepted_delivery=accepted_delivery,
	)
	if findings:
		raise PrincipalError(findings[0][1])
	return _status(status, docstatus, submitting), warning


def evaluate_decision(decision):
	if clean(decision) not in DECISIONS:
		raise PrincipalError("Decision must be blank, Accepted, Partial, or Rejected.")
	return clean(decision)


def evaluate_recall_bulletin(*, campaign_code, title, make, make_found, campaign_kind, units):
	if not clean(campaign_code):
		raise PrincipalError("Campaign code is required.")
	if not clean(title):
		raise PrincipalError("Title is required.")
	if not clean(make):
		raise PrincipalError("Make is required.")
	if not make_found:
		raise PrincipalError("Make was not found.")
	if clean(campaign_kind) not in CAMPAIGN_KINDS:
		raise PrincipalError("Campaign kind must be Recall or Bulletin.")
	seen = set()
	for unit in units or ():
		chassis = clean(unit.get("chassis") if isinstance(unit, dict) else getattr(unit, "chassis", ""))
		dealer = clean(unit.get("dealer") if isinstance(unit, dict) else getattr(unit, "dealer", ""))
		dealer_found = (
			unit.get("dealer_found") if isinstance(unit, dict) else getattr(unit, "dealer_found", False)
		)
		dealer_status = (
			unit.get("dealer_status") if isinstance(unit, dict) else getattr(unit, "dealer_status", "")
		)
		appointed = unit.get("appointed") if isinstance(unit, dict) else getattr(unit, "appointed", False)
		claim = clean(unit.get("claim") if isinstance(unit, dict) else getattr(unit, "claim", ""))
		claim_found = (
			unit.get("claim_found") if isinstance(unit, dict) else getattr(unit, "claim_found", True)
		)
		claim_dealer = clean(
			unit.get("claim_dealer") if isinstance(unit, dict) else getattr(unit, "claim_dealer", "")
		)
		claim_chassis = clean(
			unit.get("claim_chassis") if isinstance(unit, dict) else getattr(unit, "claim_chassis", "")
		)
		unit_status = clean(
			unit.get("unit_status") if isinstance(unit, dict) else getattr(unit, "unit_status", "")
		)
		if not chassis:
			raise PrincipalError("Chassis is required.")
		if chassis in seen:
			raise PrincipalError("This chassis is already on that campaign.")
		seen.add(chassis)
		if not dealer:
			raise PrincipalError("Dealer is required.")
		if not dealer_found:
			raise PrincipalError("Dealer was not found.")
		require_active_dealer(dealer_status)
		if not appointed:
			raise PrincipalError("The dealer is not appointed for that make.")
		if unit_status and unit_status not in UNIT_STATUSES:
			raise PrincipalError("Unit status must be Open or Claimed.")
		if claim:
			if not claim_found:
				raise PrincipalError("Network Warranty Claim was not found.")
			if claim_dealer != dealer or claim_chassis != chassis:
				raise PrincipalError("The claim must name the same dealer and chassis.")
		elif unit_status == "Claimed":
			raise PrincipalError("A claimed chassis needs a Network Warranty Claim.")
	return clean(campaign_code), clean(title)


def inspect_import_headers(headers):
	names = [clean(header).lower() for header in headers]
	blocked = [name for name in names if name in BLOCKED_COLUMNS]
	if blocked:
		raise PrincipalError(
			"The file contains a column this slice does not accept: " + ", ".join(blocked) + "."
		)
	return names


def inspect_import_dealers(dealer_codes, batch_dealer):
	codes = {clean(code) for code in dealer_codes if clean(code)}
	expected = clean(batch_dealer)
	if not expected:
		raise PrincipalError("Intake Batch dealer is required.")
	if not codes:
		raise PrincipalError("The file has no dealer code.")
	if codes != {expected}:
		raise PrincipalError("The file mixes dealer codes.")


def _require_dealer_make(dealer, dealer_found, dealer_status, make, make_found, appointed):
	if not clean(dealer):
		raise PrincipalError("Dealer is required.")
	if not dealer_found:
		raise PrincipalError("Dealer was not found.")
	require_active_dealer(dealer_status)
	if not clean(make):
		raise PrincipalError("Make is required.")
	if not make_found:
		raise PrincipalError("Make was not found.")
	if not appointed:
		raise PrincipalError("The dealer is not appointed for that make.")


def _check_quantity(value):
	if value is None or value == "":
		return
	if isinstance(value, bool) or not isinstance(value, int) or value < 0:
		raise PrincipalError("Quantity must be a whole number of zero or more.")


def _check_odometer(value):
	if value is None or value == "":
		return
	if isinstance(value, bool) or not isinstance(value, int) or value < 0:
		raise PrincipalError("Odometer must be a whole number of zero or more.")


def _as_date(value, label):
	if value is None or value == "":
		return None
	if isinstance(value, datetime):
		return value.date()
	if isinstance(value, date):
		return value
	text = clean(value)
	try:
		return date.fromisoformat(text)
	except ValueError as exc:
		raise PrincipalError(label + " must be YYYY-MM-DD.") from exc


def _status(status, docstatus, submitting):
	if submitting or docstatus == 1:
		return SUBMITTED
	if docstatus == 2:
		return DRAFT
	if clean(status) in ("", DRAFT):
		return DRAFT
	raise PrincipalError("A draft stays Draft until it is submitted.")
