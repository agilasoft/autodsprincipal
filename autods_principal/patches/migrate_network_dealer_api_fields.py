# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Copy legacy Network Dealer Custom Fields onto native API Connection fields."""

from autods_principal.rules import CONNECTED, FAILED, LEGACY_NOT_TESTED, NOT_TESTED, clean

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
NATIVE_FIELDS = tuple(CUSTOM_TO_NATIVE.values())
MASK_CHARS = set("*•")


def execute():
	import frappe

	if not frappe.db.exists("DocType", "Network Dealer"):
		return
	if not _native_fields_exist(frappe):
		return
	custom_fields = _existing_custom_fields(frappe)
	if custom_fields:
		_copy_custom_values(frappe, custom_fields)
	_normalize_native_status(frappe)
	if custom_fields and _native_copy_verified(frappe, custom_fields):
		_remove_legacy_custom_fields(frappe, custom_fields)


def is_masked_secret(value):
	text = clean(value)
	if not text:
		return True
	return set(text) <= MASK_CHARS


def normalize_connection_status(value):
	status = clean(value)
	if status == LEGACY_NOT_TESTED or not status:
		return NOT_TESTED
	if status in (NOT_TESTED, CONNECTED, FAILED):
		return status
	return NOT_TESTED


def native_value_blank(field, value):
	if field in PASSWORD_FIELDS:
		return is_masked_secret(value)
	if field == "enable_integration":
		return value in (None, "", 0, "0")
	return value in (None, "")


def plan_row_migration(native, custom, decrypt_password):
	"""Return native updates. Does not enable integration. Does not overwrite native values."""
	updates = {}
	for custom_name, native_name in CUSTOM_TO_NATIVE.items():
		if custom_name not in custom:
			continue
		incoming = custom.get(custom_name)
		current = native.get(native_name)
		if native_name in PASSWORD_FIELDS:
			if not native_value_blank(native_name, current):
				continue
			secret = decrypt_password(custom_name)
			if is_masked_secret(secret):
				continue
			updates[native_name] = secret
			continue
		if native_name == "enable_integration":
			continue
		if native_name == "api_base_url":
			continue
		if not native_value_blank(native_name, current):
			continue
		if incoming in (None, ""):
			continue
		updates[native_name] = incoming
	status = updates.get("connection_status", native.get("connection_status"))
	normalized = normalize_connection_status(status)
	if normalized == CONNECTED:
		normalized = NOT_TESTED
	if native.get("connection_status") != normalized or "connection_status" in updates:
		updates["connection_status"] = normalized
	updates["enable_integration"] = 0
	return updates


def _native_fields_exist(frappe):
	return all(frappe.db.has_column("Network Dealer", field) for field in NATIVE_FIELDS)


def _existing_custom_fields(frappe):
	found = []
	for fieldname in CUSTOM_TO_NATIVE:
		if frappe.db.exists("Custom Field", {"dt": "Network Dealer", "fieldname": fieldname}):
			found.append(fieldname)
		elif frappe.db.has_column("Network Dealer", fieldname):
			found.append(fieldname)
	return found


def _copy_custom_values(frappe, custom_fields):
	from frappe.utils.password import get_decrypted_password, set_encrypted_password

	columns = [
		"name",
		*NATIVE_FIELDS,
		*[name for name in custom_fields if frappe.db.has_column("Network Dealer", name)],
	]
	rows = frappe.db.sql(
		"select {cols} from `tabNetwork Dealer`".format(cols=", ".join(f"`{col}`" for col in columns)),
		as_dict=True,
	)
	for row in rows:
		name = row.get("name")

		def decrypt_password(custom_name, dealer=name):
			try:
				return get_decrypted_password(
					"Network Dealer",
					dealer,
					custom_name,
					raise_exception=False,
				)
			except Exception:
				return ""

		native = {field: row.get(field) for field in NATIVE_FIELDS}
		custom = {field: row.get(field) for field in custom_fields}
		updates = plan_row_migration(native, custom, decrypt_password)
		password_updates = {field: updates.pop(field) for field in list(updates) if field in PASSWORD_FIELDS}
		if updates:
			frappe.db.set_value("Network Dealer", name, updates, update_modified=False)
		for field, secret in password_updates.items():
			set_encrypted_password("Network Dealer", name, secret, field)


def _normalize_native_status(frappe):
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
	frappe.db.sql(
		"""
		update `tabNetwork Dealer`
		set connection_status=%s
		where connection_status=%s
		""",
		(NOT_TESTED, CONNECTED),
	)


def _native_copy_verified(frappe, custom_fields):
	from frappe.utils.password import get_decrypted_password

	for custom_name, native_name in CUSTOM_TO_NATIVE.items():
		if custom_name not in custom_fields:
			continue
		if native_name not in PASSWORD_FIELDS:
			continue
		if not frappe.db.has_column("Network Dealer", custom_name):
			continue
		names = frappe.get_all("Network Dealer", pluck="name")
		for name in names:
			try:
				legacy = get_decrypted_password("Network Dealer", name, custom_name, raise_exception=False)
			except Exception:
				legacy = ""
			if is_masked_secret(legacy):
				continue
			try:
				native = get_decrypted_password("Network Dealer", name, native_name, raise_exception=False)
			except Exception:
				native = ""
			if is_masked_secret(native):
				return False
	return _native_fields_exist(frappe)


def _remove_legacy_custom_fields(frappe, custom_fields):
	for fieldname in custom_fields:
		custom = frappe.db.exists("Custom Field", {"dt": "Network Dealer", "fieldname": fieldname})
		if custom:
			frappe.delete_doc("Custom Field", custom, force=True, ignore_permissions=True)
		for setter in frappe.get_all(
			"Property Setter",
			filters={"doc_type": "Network Dealer", "field_name": fieldname},
			pluck="name",
		):
			frappe.delete_doc("Property Setter", setter, force=True, ignore_permissions=True)
