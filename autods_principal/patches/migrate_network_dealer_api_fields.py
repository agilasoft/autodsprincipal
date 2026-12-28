# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Copy legacy Network Dealer Custom Fields onto native API Connection fields."""

from autods_principal.rules import (
	CONNECTED,
	FAILED,
	LEGACY_NOT_TESTED,
	NOT_TESTED,
	OFF_AUTODS,
	ON_AUTODS,
	clean,
	derive_api_base_url,
)

CUSTOM_TO_NATIVE = {
	"custom_api_base_url": "api_base_url",
	"custom_api_key": "api_key",
	"custom_api_secret": "api_secret",
	"custom_enable_integration": "enable_integration",
	"custom_connection_status": "connection_status",
	"custom_last_connection_test": "last_connection_test",
	"custom_last_successful_sync": "last_successful_sync",
	"custom_last_connection_error": "last_connection_error",
}
PASSWORD_FIELDS = {"api_key", "api_secret"}
RECOGNIZED_LEGACY_FIELDS = frozenset({*CUSTOM_TO_NATIVE, "custom_api_connection"})
NATIVE_FIELDS = (
	*CUSTOM_TO_NATIVE.values(),
	"site_identifier",
	"participation",
	"credential_destination",
	"connection_revision",
)
MASK_CHARS = set("*•")
CONFLICT_NATIVE_KEPT = "native credential kept"
CONFLICT_MIXED_SOURCE = "mixed-source credential pair"


class MigrationError(Exception):
	"""Legacy Network Dealer API fields could not be migrated safely."""


def execute():
	migrate_network_dealer_api_fields(corrective=False)


def migrate_network_dealer_api_fields(*, corrective):
	import frappe

	if not frappe.db.exists("DocType", "Network Dealer"):
		return
	_require_native_schema(frappe)
	custom_fields = _existing_custom_fields(frappe)
	conflicts = []
	copied_legacy = False
	if custom_fields:
		row_conflicts, copied_legacy = _copy_custom_values(frappe, custom_fields)
		conflicts.extend(row_conflicts)
	_fill_derived_api_base_url(frappe)
	_clear_off_autods_urls(frappe)
	if custom_fields:
		verified, verify_conflicts = _native_copy_verified(frappe, custom_fields)
		conflicts.extend(verify_conflicts)
		if not verified:
			_report_conflicts(frappe, conflicts)
			raise MigrationError("Legacy Network Dealer credentials could not be verified.")
		_remove_legacy_custom_fields(frappe, custom_fields)
		_verify_legacy_cleanup(frappe, custom_fields)
	_report_conflicts(frappe, conflicts)
	if corrective:
		_normalize_blank_status(frappe)
	return {"copied_legacy": copied_legacy, "conflicts": conflicts}


def is_masked_secret(value):
	text = clean(value)
	if not text:
		return True
	return set(text) <= MASK_CHARS


def is_dummy_or_blank(value):
	return is_masked_secret(value)


def normalize_connection_status(value):
	status = clean(value)
	if status == LEGACY_NOT_TESTED or not status:
		return NOT_TESTED
	if status in (NOT_TESTED, CONNECTED, FAILED):
		return status
	return NOT_TESTED


def native_password_present(decrypt_native, field):
	secret = decrypt_native(field)
	if secret is None:
		return False
	return not is_masked_secret(secret)


def plan_row_migration(native, custom, decrypt_password, decrypt_native=None):
	"""Return native updates. Does not enable integration. Does not overwrite native credentials.

	Obsolete leftover columns with no legacy values do not change a native config.
	A mixed-source pair keeps native credentials and does not fill the missing
	native field from the other source.
	"""
	updates = {}
	conflicts = []
	decrypt_native = decrypt_native or (lambda field: native.get(field))
	native_key = native_password_present(decrypt_native, "api_key")
	native_secret = native_password_present(decrypt_native, "api_secret")
	legacy_key = _legacy_secret(custom, decrypt_password, "custom_api_key")
	legacy_secret = _legacy_secret(custom, decrypt_password, "custom_api_secret")
	mixed = (native_key and not native_secret and bool(legacy_secret)) or (
		native_secret and not native_key and bool(legacy_key)
	)
	copied_password = False
	for custom_name, native_name in CUSTOM_TO_NATIVE.items():
		if custom_name not in custom:
			continue
		incoming = custom.get(custom_name)
		current = native.get(native_name)
		if native_name in PASSWORD_FIELDS:
			if native_password_present(decrypt_native, native_name):
				legacy = decrypt_password(custom_name)
				if legacy and not is_masked_secret(legacy) and legacy != decrypt_native(native_name):
					conflicts.append(native_name)
				continue
			if mixed:
				conflicts.append(native_name)
				continue
			secret = decrypt_password(custom_name)
			if secret is None or is_masked_secret(secret):
				continue
			updates[native_name] = secret
			copied_password = True
			continue
		if native_name == "enable_integration":
			continue
		if native_name == "api_base_url":
			continue
		if native_name == "connection_status":
			if current not in (None, ""):
				continue
		elif current not in (None, ""):
			continue
		if incoming in (None, ""):
			continue
		updates[native_name] = incoming
	copied_values = bool(updates) or copied_password
	status = updates.get("connection_status", native.get("connection_status"))
	normalized = normalize_connection_status(status)
	if copied_values and "connection_status" in updates and normalized == CONNECTED:
		normalized = NOT_TESTED
	if copied_values and native.get("connection_status") in (None, "") and normalized == CONNECTED:
		normalized = NOT_TESTED
	if copied_values and (native.get("connection_status") != normalized or "connection_status" in updates):
		updates["connection_status"] = normalized
	if copied_values:
		updates["enable_integration"] = 0
	if mixed:
		for field in PASSWORD_FIELDS:
			if field not in conflicts:
				conflicts.append(field)
	return updates, conflicts


def _legacy_secret(custom, decrypt_password, custom_name):
	if custom_name not in custom:
		return ""
	secret = decrypt_password(custom_name)
	if secret is None or is_masked_secret(secret):
		return ""
	return secret


def _require_native_schema(frappe):
	required = (
		"api_base_url",
		"api_key",
		"api_secret",
		"enable_integration",
		"connection_status",
		"connection_revision",
		"credential_destination",
		"connection_failure_category",
	)
	missing = [field for field in required if not frappe.db.has_column("Network Dealer", field)]
	if missing:
		raise MigrationError("Native Network Dealer API Connection fields are missing.")


def _existing_custom_fields(frappe):
	found = []
	seen = set()
	for fieldname in RECOGNIZED_LEGACY_FIELDS:
		if fieldname in seen:
			continue
		if frappe.db.exists("Custom Field", {"dt": "Network Dealer", "fieldname": fieldname}):
			found.append(fieldname)
			seen.add(fieldname)
	for row in frappe.get_all(
		"Custom Field",
		filters={"dt": "Network Dealer"},
		fields=["fieldname"],
	):
		name = row.fieldname
		if name in RECOGNIZED_LEGACY_FIELDS and name not in seen:
			found.append(name)
			seen.add(name)
	return found


def _auth_row_exists(frappe, dealer, fieldname):
	return bool(
		frappe.db.exists(
			"__Auth",
			{"doctype": "Network Dealer", "name": dealer, "fieldname": fieldname, "encrypted": 1},
		)
	)


def _decrypt_field(frappe, dealer, fieldname, *, required):
	from frappe.utils.password import get_decrypted_password

	if not _auth_row_exists(frappe, dealer, fieldname):
		return None
	try:
		value = get_decrypted_password("Network Dealer", dealer, fieldname, raise_exception=True)
	except Exception as exc:
		raise MigrationError("A stored password could not be decrypted.") from exc
	if required and value is None:
		raise MigrationError("A stored password could not be decrypted.")
	return value


def _copy_custom_values(frappe, custom_fields):
	from frappe.utils.password import set_encrypted_password

	conflicts = []
	copied_legacy = False
	columns = ["name", "participation", "site_identifier"]
	for field in (
		"api_base_url",
		"api_key",
		"api_secret",
		"enable_integration",
		"connection_status",
		"last_connection_test",
		"last_successful_sync",
		"last_connection_error",
		"credential_destination",
		"connection_revision",
	):
		if frappe.db.has_column("Network Dealer", field):
			columns.append(field)
	for name in custom_fields:
		if name in CUSTOM_TO_NATIVE and frappe.db.has_column("Network Dealer", name) and name not in columns:
			columns.append(name)
	rows = frappe.db.sql(
		"select {cols} from `tabNetwork Dealer`".format(cols=", ".join(f"`{col}`" for col in columns)),
		as_dict=True,
	)
	for row in rows:
		name = row.get("name")

		def decrypt_password(custom_name, dealer=name):
			return _decrypt_field(frappe, dealer, custom_name, required=True)

		def decrypt_native(native_name, dealer=name):
			return _decrypt_field(frappe, dealer, native_name, required=True)

		native = {field: row.get(field) for field in columns if field != "name"}
		custom = {field: row.get(field) for field in custom_fields if field in row}
		updates, row_conflicts = plan_row_migration(native, custom, decrypt_password, decrypt_native)
		for field in row_conflicts:
			reason = CONFLICT_MIXED_SOURCE if field in PASSWORD_FIELDS and _is_mixed_pair(
				native, custom, decrypt_password, decrypt_native
			) else CONFLICT_NATIVE_KEPT
			conflicts.append({"dealer": name, "field": field, "reason": reason})
		password_updates = {field: updates.pop(field) for field in list(updates) if field in PASSWORD_FIELDS}
		if updates:
			copied_legacy = True
			frappe.db.set_value("Network Dealer", name, updates, update_modified=False)
		for field, secret in password_updates.items():
			if native_password_present(decrypt_native, field):
				continue
			copied_legacy = True
			set_encrypted_password("Network Dealer", name, secret, field)
			stored = _decrypt_field(frappe, name, field, required=True)
			if stored != secret:
				raise MigrationError("A migrated password could not be verified.")
			frappe.db.set_value("Network Dealer", name, field, "*" * len(secret), update_modified=False)
	return conflicts, copied_legacy


def _is_mixed_pair(native, custom, decrypt_password, decrypt_native):
	native_key = native_password_present(decrypt_native, "api_key")
	native_secret = native_password_present(decrypt_native, "api_secret")
	legacy_key = _legacy_secret(custom, decrypt_password, "custom_api_key")
	legacy_secret = _legacy_secret(custom, decrypt_password, "custom_api_secret")
	return (native_key and not native_secret and bool(legacy_secret)) or (
		native_secret and not native_key and bool(legacy_key)
	)


def _fill_derived_api_base_url(frappe):
	if not frappe.db.has_column("Network Dealer", "api_base_url"):
		raise MigrationError("Native Network Dealer API Connection fields are missing.")
	rows = frappe.get_all(
		"Network Dealer",
		fields=["name", "participation", "site_identifier", "api_base_url"],
	)
	for row in rows:
		if clean(row.participation) != ON_AUTODS or not clean(row.site_identifier):
			continue
		derived = derive_api_base_url(row.site_identifier)
		if clean(row.api_base_url) == derived:
			continue
		frappe.db.set_value("Network Dealer", row.name, "api_base_url", derived, update_modified=False)


def _clear_off_autods_urls(frappe):
	if not frappe.db.has_column("Network Dealer", "api_base_url"):
		return
	fields = ["name", "participation", "api_base_url"]
	if frappe.db.has_column("Network Dealer", "credential_destination"):
		fields.append("credential_destination")
	rows = frappe.get_all("Network Dealer", fields=fields)
	for row in rows:
		if clean(row.participation) != OFF_AUTODS:
			continue
		values = {}
		if clean(row.api_base_url):
			values["api_base_url"] = ""
		if "credential_destination" in fields and clean(getattr(row, "credential_destination", "")):
			values["credential_destination"] = ""
		if values:
			frappe.db.set_value("Network Dealer", row.name, values, update_modified=False)


def _native_copy_verified(frappe, custom_fields):
	conflicts = []
	for custom_name, native_name in CUSTOM_TO_NATIVE.items():
		if custom_name not in custom_fields or native_name not in PASSWORD_FIELDS:
			continue
		names = frappe.get_all("Network Dealer", pluck="name")
		for name in names:
			legacy = _decrypt_field(frappe, name, custom_name, required=True)
			if is_masked_secret(legacy):
				continue
			native = _decrypt_field(frappe, name, native_name, required=True)
			if is_masked_secret(native):
				return False, conflicts
			if native != legacy:
				conflicts.append({"dealer": name, "field": native_name, "reason": CONFLICT_NATIVE_KEPT})
	return True, conflicts


def _remove_legacy_custom_fields(frappe, custom_fields):
	for fieldname in custom_fields:
		if fieldname not in RECOGNIZED_LEGACY_FIELDS:
			continue
		custom = frappe.db.exists("Custom Field", {"dt": "Network Dealer", "fieldname": fieldname})
		if custom:
			frappe.delete_doc("Custom Field", custom, force=True, ignore_permissions=True)
		for setter in frappe.get_all(
			"Property Setter",
			filters={"doc_type": "Network Dealer", "field_name": fieldname},
			pluck="name",
		):
			frappe.delete_doc("Property Setter", setter, force=True, ignore_permissions=True)


def _verify_legacy_cleanup(frappe, custom_fields):
	remaining = []
	for fieldname in custom_fields:
		if fieldname not in RECOGNIZED_LEGACY_FIELDS:
			continue
		if frappe.db.exists("Custom Field", {"dt": "Network Dealer", "fieldname": fieldname}):
			remaining.append(fieldname)
	if remaining:
		raise MigrationError("Recognized legacy Network Dealer fields could not be removed.")


def _normalize_blank_status(frappe):
	if not frappe.db.has_column("Network Dealer", "connection_status"):
		return
	frappe.db.sql(
		"""
		update `tabNetwork Dealer`
		set connection_status=%s
		where ifnull(connection_status, '') in ('', %s)
		""",
		(NOT_TESTED, LEGACY_NOT_TESTED),
	)


def _report_conflicts(frappe, conflicts):
	for item in conflicts:
		frappe.log_error(
			title="Network Dealer credential conflict",
			message="Dealer {} field {}: {}.".format(item.get("dealer"), item.get("field"), item.get("reason")),
		)
