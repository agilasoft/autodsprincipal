# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Keep the published principal webhook path. The methods live in Dealers."""

from autods_principal.dealers.integration import ping, receive_export

__all__ = ["ping", "receive_export"]
