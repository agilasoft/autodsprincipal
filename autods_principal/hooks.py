app_name = "autods_principal"
app_title = "Dealers"
app_publisher = "Agilasoft Technologies Inc."
app_description = "Principal Dealers app for AutoDS."
app_email = "info@agilasoft.com"
app_license = "mit"
app_logo_url = "/assets/autods_principal/images/autods-logo.png"
app_home = "/desk/dealers"

add_to_apps_screen = [
	{
		"name": app_name,
		"logo": app_logo_url,
		"title": app_title,
		"route": app_home,
	}
]

# The principal site uses the AutoDS mark for the favicon and the splash.
website_context = {
	"favicon": "/assets/autods_principal/images/autods-favicon.png",
	"splash_image": app_logo_url,
}

after_install = "autods_principal.install.after_install"
after_migrate = "autods_principal.install.after_migrate"

scheduler_events = {
	"hourly": ["autods_principal.dealer_mgt.sync.pull_enabled_connections"],
}

permission_query_conditions = {
	"Network Dealer": "autods_principal.permissions.network_dealer_query",
	"Dealer Make Appointment": "autods_principal.permissions.dealer_document_query",
	"Principal Target Issue": "autods_principal.permissions.dealer_document_query",
	"Retail Delivery Report": "autods_principal.permissions.dealer_document_query",
	"Network Warranty Claim": "autods_principal.permissions.dealer_document_query",
	"Recall and Bulletin": "autods_principal.permissions.dealer_document_query",
	"Intake Batch": "autods_principal.permissions.dealer_document_query",
	"AutoDS Export": "autods_principal.permissions.dealer_document_query",
	"Dealer Connection": "autods_principal.permissions.dealer_document_query",
	"Dealer Sync Log": "autods_principal.permissions.dealer_document_query",
}

has_permission = {
	"Network Dealer": "autods_principal.permissions.has_dealer_permission",
	"Dealer Make Appointment": "autods_principal.permissions.has_dealer_permission",
	"Principal Target Issue": "autods_principal.permissions.has_dealer_permission",
	"Retail Delivery Report": "autods_principal.permissions.has_dealer_permission",
	"Network Warranty Claim": "autods_principal.permissions.has_dealer_permission",
	"Recall and Bulletin": "autods_principal.permissions.has_dealer_permission",
	"Intake Batch": "autods_principal.permissions.has_dealer_permission",
	"AutoDS Export": "autods_principal.permissions.has_dealer_permission",
	"Dealer Connection": "autods_principal.permissions.has_dealer_permission",
	"Dealer Sync Log": "autods_principal.permissions.has_dealer_permission",
}

user_data_fields = [
	{
		"doctype": "Retail Delivery Report",
		"filter_by": "chassis",
		"redact_fields": ["chassis"],
		"partial": 1,
	},
	{
		"doctype": "Network Warranty Claim",
		"filter_by": "chassis",
		"redact_fields": ["chassis"],
		"partial": 1,
	},
	{
		"doctype": "Recall Bulletin Unit",
		"filter_by": "chassis",
		"redact_fields": ["chassis"],
		"partial": 1,
	},
]
