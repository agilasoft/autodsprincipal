frappe.ui.form.on("Dealer Connection", {
	refresh(frm) {
		if (frm.is_new()) {
			return;
		}
		frm.add_custom_button(__("Connect"), () => {
			frm.call("connect").then(() => frm.reload_doc());
		});
		frm.add_custom_button(__("Pull Export"), () => {
			frm.call("pull_export").then(() => frm.reload_doc());
		});
		if (!can_diagnose_remote_settings(frm)) {
			return;
		}
		frm.add_custom_button(
			__("Diagnose Remote Settings"),
			() => diagnose_remote_settings(frm),
			__("Connection")
		);
	},
});

function can_diagnose_remote_settings(frm) {
	if (frm.is_new()) {
		return false;
	}
	return Boolean(frm.perm && frm.perm[0] && frm.perm[0].write);
}

function diagnose_remote_settings(frm) {
	if (frm._diagnosing_remote_settings) {
		return;
	}
	if (frm.is_dirty()) {
		frappe.msgprint(__("Save the Dealer Connection before diagnosing remote settings."));
		return;
	}
	frm._diagnosing_remote_settings = true;
	frm.call({
		method: "diagnose_remote_settings",
		doc: frm.doc,
		freeze: true,
		freeze_message: __("Diagnosing remote settings..."),
	})
		.then((response) => {
			show_remote_settings_diagnostic(response && response.message);
		})
		.catch((error) => {
			const message =
				(error && (error.message || error._server_messages)) ||
				__("The remote settings diagnostic could not be completed.");
			frappe.msgprint({
				title: __("Diagnose Remote Settings"),
				message: frappe.utils.escape_html(String(message)),
				indicator: "red",
			});
		})
		.always(() => {
			frm._diagnosing_remote_settings = false;
		});
}

function diagnostic_text(value) {
	return frappe.utils.escape_html(value == null ? "" : String(value));
}

function check_status_label(check) {
	const status = check && check.status ? String(check.status) : "skipped";
	return diagnostic_text(status);
}

function match_label(check) {
	if (!check) {
		return diagnostic_text("unavailable");
	}
	return check.match ? __("Match") : __("Mismatch");
}

function show_remote_settings_diagnostic(result) {
	const payload = result || {};
	const checks = payload.checks || {};
	const authentication = checks.authentication || {};
	const settings_read = checks.principal_settings_read || {};
	const site = checks.site_identifier || {};
	const code = checks.dealer_code || {};
	const findings = (payload.findings || [])
		.map((row) => {
			const message = diagnostic_text(row && row.message);
			const recommendation = diagnostic_text(row && row.recommendation);
			return `<li>${message}${recommendation ? `<br>${recommendation}` : ""}</li>`;
		})
		.join("");
	const recommendations = (payload.recommendations || [])
		.map((row) => `<li>${diagnostic_text(row)}</li>`)
		.join("");
	const dialog = new frappe.ui.Dialog({
		title: __("Diagnose Remote Settings"),
		fields: [
			{
				fieldtype: "HTML",
				fieldname: "diagnostic",
				options: `
					<p><strong>${__("Status")}:</strong> ${diagnostic_text(payload.status || "failed")}</p>
					<p><strong>${__("Remote URL")}:</strong> ${diagnostic_text(payload.remote_url)}</p>
					<p><strong>${__("Authentication")}:</strong> ${check_status_label(authentication)}</p>
					<p><strong>${__("Principal Settings read")}:</strong> ${check_status_label(settings_read)}</p>
					<p><strong>${__("Site Identifier")}:</strong> ${__("Expected")} ${diagnostic_text(site.expected)}
						· ${__("Actual")} ${diagnostic_text(site.actual)}
						· ${diagnostic_text(match_label(site))}</p>
					<p><strong>${__("Dealer Code")}:</strong> ${__("Expected")} ${diagnostic_text(code.expected)}
						· ${__("Actual")} ${diagnostic_text(code.actual)}
						· ${diagnostic_text(match_label(code))}</p>
					<p><strong>${__("Findings")}:</strong></p>
					<ul>${findings || `<li>${diagnostic_text(__("None"))}</li>`}</ul>
					<p><strong>${__("Recommendations")}:</strong></p>
					<ul>${recommendations || `<li>${diagnostic_text(__("None"))}</li>`}</ul>
				`,
			},
		],
	});
	dialog.show();
}
