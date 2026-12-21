# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""First-slice rules. This module does not import Frappe."""

from datetime import date, datetime

DRAFT = "Draft"
SUBMITTED = "Submitted"
ON_AUTODS = "On AutoDS"
OFF_AUTODS = "Off AutoDS"
ACTIVE = "Active"
SUSPENDED = "Suspended"
ENDED = "Ended"
SOURCES = ("AutoDS", "Manual", "File")
DECISIONS = ("", "Accepted", "Partial", "Rejected")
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
	return {
		"dealer_code": code,
		"legal_name": name,
		"participation": part,
		"status": state,
		"site_identifier": site,
	}


def require_active_dealer(status):
	if clean(status) != ACTIVE:
		raise PrincipalError("A Suspended or Ended dealer cannot receive a new fact.")


def evaluate_appointment(
	*, dealer, dealer_found, make, make_found, start_date, end_date, duplicate=False
):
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
	_require_dealer_make(dealer, dealer_found, dealer_status, make, make_found, appointed)
	if not clean(chassis):
		raise PrincipalError("Chassis is required.")
	if not _as_date(delivery_date, "Delivery date"):
		raise PrincipalError("Delivery date is required.")
	if clean(source) not in SOURCES:
		raise PrincipalError("Source must be AutoDS, Manual, or File.")
	if duplicate:
		raise PrincipalError("This chassis is already reported for that make.")
	return _status(status, docstatus, submitting)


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
	if not clean(dealer):
		raise PrincipalError("Dealer is required.")
	if not dealer_found:
		raise PrincipalError("Dealer was not found.")
	require_active_dealer(dealer_status)
	if not clean(chassis):
		raise PrincipalError("Chassis is required.")
	if not _as_date(failure_date, "Failure date"):
		raise PrincipalError("Failure date is required.")
	_check_odometer(odometer)
	if clean(decision) not in DECISIONS:
		raise PrincipalError("Decision must be blank, Accepted, Partial, or Rejected.")
	warning = 0
	if not accepted_delivery:
		if clean(participation) == ON_AUTODS:
			raise PrincipalError("An On AutoDS claim needs an accepted retail delivery.")
		warning = 1
	return _status(status, docstatus, submitting), warning


def evaluate_decision(decision):
	if clean(decision) not in DECISIONS:
		raise PrincipalError("Decision must be blank, Accepted, Partial, or Rejected.")
	return clean(decision)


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
