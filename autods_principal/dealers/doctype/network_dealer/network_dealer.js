frappe.ui.form.on("Network Dealer", {
	refresh(frm) {
		paint_connection_status(frm);
		if (!can_test_connection(frm)) {
			return;
		}
		frm.add_custom_button(__("Test Connection"), () => {
			if (frm._testing_connection) {
				return;
			}
			if (frm.is_dirty()) {
				frappe.msgprint(__("Save the Network Dealer before testing the connection."));
				return;
			}
			frm._testing_connection = true;
			frm.call({
				method: "test_connection",
				doc: frm.doc,
				freeze: true,
				freeze_message: __("Testing connection..."),
			})
				.then((response) => {
					show_connection_checks(response && response.message);
					return frm.reload_doc();
				})
				.always(() => {
					frm._testing_connection = false;
				});
		});
	},
});

function can_test_connection(frm) {
	if (frm.is_new() || frm.is_dirty()) {
		return false;
	}
	if (frm.doc.participation !== "On AutoDS" || frm.doc.status !== "Active") {
		return false;
	}
	if (!(frm.perm && frm.perm[0] && frm.perm[0].write)) {
		return false;
	}
	return frappe.user.has_role("System Manager") || frappe.user.has_role("Principal Administrator") || frappe.session.user === "Administrator";
}

function paint_connection_status(frm) {
	const colors = {
		Connected: "green",
		Failed: "red",
		"Not Tested": "orange",
	};
	const status = frm.doc.connection_status;
	if (!status || frm.doc.participation !== "On AutoDS") {
		return;
	}
	frm.page.set_indicator(__(status), colors[status] || "gray");
}

function show_connection_checks(result) {
	const payload = result || {};
	const checks = payload.checks || {};
	const ping = checks.ping && checks.ping.ok ? __("Ping: pong") : __("Ping: failed");
	const auth_user = checks.auth && checks.auth.user ? frappe.utils.escape_html(checks.auth.user) : "";
	const auth = checks.auth && checks.auth.ok ? __("Authenticated user: {0}", [auth_user]) : __("Authenticated user: failed");
	const companies = (checks.companies || [])
		.map((row) => {
			if (row && row.ok) {
				return frappe.utils.escape_html(row.company || "");
			}
			return __("failed");
		})
		.join(", ");
	const company_line = companies ? __("Companies: {0}", [companies]) : __("Companies: none mapped");
	const category = payload.failure_category
		? `<br>${__("Failure category")}: ${frappe.utils.escape_html(payload.failure_category)}`
		: "";
	const error = payload.error ? `<br>${frappe.utils.escape_html(payload.error)}` : "";
	const auth_only = payload.auth_only
		? `<br>${frappe.utils.escape_html(__("Auth-only connectivity: map a company before enabling integration."))}`
		: "";
	frappe.msgprint({
		title: payload.ok ? __("Connected") : __("Connection test"),
		message: `${ping}<br>${auth}<br>${company_line}${auth_only}${category}${error}`,
		indicator: payload.ok ? "green" : "red",
	});
}
