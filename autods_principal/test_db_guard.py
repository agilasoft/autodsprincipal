# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Refuse production sites and require an explicit local test environment."""

from __future__ import annotations

import os

PRODUCTION_MARKERS = (
	"frappe.cloud",
	"autods.s.frappe.cloud",
)
REQUIRED_ENV = ("FRAPPE_SITE", "FRAPPE_BENCH", "AUTODS_TEST_ENV")


class TestEnvironmentError(Exception):
	"""Database tests cannot run in this environment."""


def test_environment_ready():
	if os.environ.get("AUTODS_TEST_ENV") != "1":
		return False
	if not os.environ.get("FRAPPE_SITE") or not os.environ.get("FRAPPE_BENCH"):
		return False
	try:
		assert_safe_test_site(os.environ.get("FRAPPE_SITE"))
	except TestEnvironmentError:
		return False
	try:
		import importlib.util

		return importlib.util.find_spec("frappe") is not None
	except ImportError:
		return False


def assert_safe_test_site(site):
	name = str(site or "").strip().lower()
	if not name:
		raise TestEnvironmentError("FRAPPE_SITE is required for database tests.")
	if os.environ.get("AUTODS_TEST_ENV") != "1":
		raise TestEnvironmentError("Database tests require AUTODS_TEST_ENV=1.")
	for marker in PRODUCTION_MARKERS:
		if marker in name:
			raise TestEnvironmentError("Database tests refuse production sites.")
	if name in {"autods.s.frappe.cloud"}:
		raise TestEnvironmentError("Database tests refuse production sites.")
	return name


def require_test_environment():
	missing = [name for name in REQUIRED_ENV if not os.environ.get(name)]
	if missing:
		raise TestEnvironmentError("Database tests require " + ", ".join(REQUIRED_ENV) + ".")
	return assert_safe_test_site(os.environ.get("FRAPPE_SITE"))
