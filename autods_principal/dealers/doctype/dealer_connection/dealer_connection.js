frappe.ui.form.on("Dealer Connection", {
	refresh(frm) {
		if (frm.is_new()) {
			return;
		}
		frm.add_custom_button(__("Connect"), () => {
			frm.call("connect").then(() => frm.reload_doc());
		});
		frm.add_custom_button(__("Pull Export"), () => {
			pull_export(frm);
		});
		if (!can_diagnose_remote_settings(frm)) {
			return;
		}
		frm.add_custom_button(
			__("Diagnose Remote Settings"),
			() => diagnose_remote_settings(frm),
			__("Connection")
		);
		frm.add_custom_button(
			__("Preview Remote Export"),
			() => preview_remote_export(frm),
			__("Connection")
		);
		frm.add_custom_button(
			__("Retrieve Remote Export"),
			() => retrieve_remote_export(frm),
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

function pull_export(frm) {
	if (frm._pulling_export) {
		return;
	}
	frm._pulling_export = true;
	frm.call({
		method: "pull_export",
		doc: frm.doc,
		freeze: true,
		freeze_message: __("Pulling export..."),
	})
		.then((response) => {
			show_pull_export_result(response && response.message);
			frm.reload_doc();
		})
		.catch((error) => {
			const message =
				(error && (error.message || error._server_messages)) ||
				__("The export could not be pulled.");
			frappe.msgprint({
				title: __("Pull Export"),
				message: frappe.utils.escape_html(String(message)),
				indicator: "red",
			});
		})
		.always(() => {
			frm._pulling_export = false;
		});
}

function pull_outcome_indicator(outcome) {
	if (outcome === "Success" || outcome === "No Changes") {
		return "green";
	}
	if (outcome === "Partial Success") {
		return "orange";
	}
	return "red";
}

function pull_count(result, fieldname) {
	if (!result || result.stats_available === 0 || result[fieldname] == null) {
		return frappe.utils.escape_html(__("Unknown"));
	}
	return frappe.utils.escape_html(String(result[fieldname]));
}

function show_pull_export_result(result) {
	const escape = (value) => frappe.utils.escape_html(value == null ? "" : String(value));
	const payload = result || {};
	const outcome = payload.outcome || "";
	const rejected = (payload.results || []).filter((row) => row && row.operation === "rejected");
	const created = Number(payload.created || 0);
	const skipped = Number(payload.skipped || 0);
	let note = "";
	if (outcome === "Partial Success" && created === 0 && skipped) {
		note = __("No additional Principal documents were created.");
	} else if (rejected.length === 1) {
		note = rejected[0].message || "";
	} else if (rejected.length > 1) {
		note = __("{0} source rows were rejected.", [String(rejected.length)]);
	}
	const log_link = payload.sync_log
		? `<p><a href="/app/dealer-sync-log/${encodeURIComponent(payload.sync_log)}">${escape(
				payload.sync_log
		  )}</a></p>`
		: "";
	const rows = (payload.results || [])
		.map(
			(row) =>
				`<tr><td>${escape(row.row_number)}</td><td>${escape(
					row.source_reference
				)}</td><td>${escape(row.operation)}</td><td>${escape(
					row.reason_code
				)}</td><td>${escape(row.target_document || row.previous_target_document)}</td><td>${escape(
					row.message
				)}</td></tr>`
		)
		.join("");
	const dialog = new frappe.ui.Dialog({
		title: __("Pull Export"),
		size: "large",
		fields: [
			{
				fieldtype: "HTML",
				fieldname: "pull_result",
				options: `
					<p><strong>${__("Business outcome")}:</strong> ${escape(outcome)}</p>
					<p><strong>${__("Technical status")}:</strong> ${escape(payload.technical_status)}</p>
					<p>${escape(payload.message || "")}</p>
					<p>${__("Created")}: ${pull_count(payload, "created")}
						· ${__("Updated")}: ${pull_count(payload, "updated")}
						· ${__("Skipped")}: ${pull_count(payload, "skipped")}
						· ${__("Rejected")}: ${pull_count(payload, "rejected")}</p>
					<p>${escape(note)}</p>
					<p><strong>${__("Synchronization log")}:</strong></p>
					${log_link || `<p>${escape(__("None"))}</p>`}
					<table class="table table-bordered table-condensed">
						<thead><tr>
							<th>${escape(__("Row"))}</th>
							<th>${escape(__("Source"))}</th>
							<th>${escape(__("Operation"))}</th>
							<th>${escape(__("Reason"))}</th>
							<th>${escape(__("Principal document"))}</th>
							<th>${escape(__("Message"))}</th>
						</tr></thead>
						<tbody>${rows || `<tr><td colspan="6">${escape(__("None"))}</td></tr>`}</tbody>
					</table>
				`,
			},
		],
	});
	dialog.show();
	if (outcome) {
		frappe.show_alert({
			message: __("Synchronization completed with {0}.", [outcome.toLowerCase()]),
			indicator: pull_outcome_indicator(outcome),
		});
	}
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

function preview_remote_export(frm) {
	if (frm._previewing_remote_export) {
		return;
	}
	if (frm.is_dirty()) {
		frappe.msgprint(__("Save the Dealer Connection before previewing the remote export."));
		return;
	}
	frm._previewing_remote_export = true;
	frm.call({
		method: "preview_remote_export",
		doc: frm.doc,
		freeze: true,
		freeze_message: __("Previewing remote export..."),
	})
		.then((response) => {
			show_remote_export_preview(response && response.message);
		})
		.catch((error) => {
			const message =
				(error && (error.message || error._server_messages)) ||
				__("The remote export preview could not be completed.");
			frappe.msgprint({
				title: __("Preview Remote Export"),
				message: frappe.utils.escape_html(String(message)),
				indicator: "red",
			});
		})
		.always(() => {
			frm._previewing_remote_export = false;
		});
}

function preview_filter_match(row, filter_name) {
	const status = row && row.import_status;
	const codes = ((row && row.findings) || []).map((item) => item && item.code);
	if (filter_name === "ready") {
		return status === "ready_for_import" || status === "ready_after_dependency";
	}
	if (filter_name === "blocked") {
		return status === "blocked" || status === "cannot_determine";
	}
	if (filter_name === "missing_make") {
		return codes.includes("missing_make") || codes.includes("missing_make_code");
	}
	if (filter_name === "missing_appointment") {
		return codes.includes("missing_dealer_appointment") || codes.includes("appointment_date_gap");
	}
	if (filter_name === "missing_delivery") {
		return (
			codes.includes("missing_delivery_dependency") ||
			codes.includes("delivery_dependency_blocked") ||
			codes.includes("matching_delivery_cancelled")
		);
	}
	if (filter_name === "already_imported") {
		return status === "already_imported";
	}
	return true;
}

function preview_local_link(doctype, name) {
	if (!name) {
		return diagnostic_text("");
	}
	const route = `/app/${encodeURIComponent(doctype)}/${encodeURIComponent(name)}`;
	return `<a href="${frappe.utils.escape_html(route)}">${diagnostic_text(name)}</a>`;
}

function preview_table(headers, rows) {
	const head = headers.map((label) => `<th>${diagnostic_text(label)}</th>`).join("");
	const body = rows
		.map((cells) => `<tr>${cells.map((cell) => `<td>${cell}</td>`).join("")}</tr>`)
		.join("");
	return `<table class="table table-bordered table-condensed"><thead><tr>${head}</tr></thead><tbody>${
		body || `<tr><td colspan="${headers.length}">${diagnostic_text(__("None"))}</td></tr>`
	}</tbody></table>`;
}

function preview_reason(row) {
	return ((row && row.findings) || [])
		.map((item) => diagnostic_text(item && item.message))
		.join("; ");
}

function preview_status_label(value) {
	const labels = {
		success: __("Success"),
		failed: __("Failed"),
		incomplete: __("Incomplete"),
		ready: __("Ready"),
		ready_after_dependency: __("Ready after another row"),
		blocked: __("Blocked"),
		empty: __("Empty"),
		unknown: __("Unknown"),
		ready_for_import: __("Ready for draft import"),
		already_imported: __("Already imported"),
		ready_for_cancellation: __("Ready for cancellation"),
		cannot_determine: __("Cannot determine"),
	};
	return labels[value] || value || "";
}

function preview_gap_action(row) {
	if (row && row.recommendation) {
		return row.recommendation;
	}
	const labels = {
		delivery_dependency_blocked: __(
			"Resolve the matching delivery blockers first. That may unblock this claim."
		),
		matching_delivery_cancelled: __("A cancelled delivery is not an available claim dependency."),
		missing_delivery_dependency: __(
			"The matching delivery is absent from this export and from readable local records."
		),
		multiple_delivery_candidates: __(
			"Review the matching remote deliveries for this chassis before import."
		),
	};
	return labels[row && row.reason] || __("Correct the blocking claim findings, then preview again.");
}

function show_remote_export_preview(result) {
	const payload = result || {};
	const summary = payload.summary || {};
	const gaps = payload.master_data_gaps || {};
	const ui_limit = payload.ui_row_limit || 100;
	let filter_name = "all";
	const dialog = new frappe.ui.Dialog({
		title: __("Preview Remote Export"),
		size: "extra-large",
		fields: [{ fieldtype: "HTML", fieldname: "preview" }],
	});

	function render() {
		const deliveries = (payload.deliveries || []).filter((row) => preview_filter_match(row, filter_name));
		const claims = (payload.claims || []).filter((row) => preview_filter_match(row, filter_name));
		const shown_deliveries = deliveries.slice(0, ui_limit);
		const shown_claims = claims.slice(0, ui_limit);
		const truncated =
			payload.truncated || deliveries.length > ui_limit || claims.length > ui_limit
				? `<p>${diagnostic_text(
						__("The dialog shows a capped subset of rows. Summary counts include every previewed row.")
				  )}</p>`
				: "";
		const filters = [
			["all", __("All records")],
			["ready", __("Ready records")],
			["blocked", __("Blocked records")],
			["missing_make", __("Missing Make")],
			["missing_appointment", __("Missing Appointment")],
			["missing_delivery", __("Missing Delivery Dependency")],
			["already_imported", __("Already Imported")],
		]
			.map(
				([value, label]) =>
					`<button type="button" class="btn btn-xs ${
						filter_name === value ? "btn-primary" : "btn-default"
					} preview-filter" data-filter="${diagnostic_text(value)}">${diagnostic_text(label)}</button>`
			)
			.join(" ");
		const gap_rows = []
			.concat(
				(gaps.missing_makes || []).map((row) => [
					diagnostic_text(__("Missing Make")),
					diagnostic_text(row.code),
					diagnostic_text((row.delivery_references || []).join(", ")),
					diagnostic_text(""),
					diagnostic_text(__("Confirm the Make code, then create it on the Make form.")),
				])
			)
			.concat(
				(gaps.missing_appointments || []).map((row) => [
					diagnostic_text(__("Missing Appointment")),
					diagnostic_text(row.make),
					diagnostic_text(String(row.affected_delivery_count || 0)),
					diagnostic_text(
						`${row.earliest_affected_delivery_date || ""} – ${row.latest_affected_delivery_date || ""}`
					),
					diagnostic_text(
						__("Confirm authorized appointment dates. Observed delivery dates are not the appointment start.")
					),
				])
			)
			.concat(
				(gaps.appointment_date_gaps || []).map((row) => [
					diagnostic_text(__("Appointment Date Gap")),
					diagnostic_text(row.make),
					diagnostic_text(String(row.affected_delivery_count || 0)),
					diagnostic_text(
						`${row.earliest_affected_delivery_date || ""} – ${row.latest_affected_delivery_date || ""}`
					),
					diagnostic_text(__("Confirm whether the existing appointment dates should cover these deliveries.")),
				])
			)
			.concat(
				(gaps.missing_delivery_dependencies || []).map((row) => [
					diagnostic_text(__("Missing Delivery Dependency")),
					diagnostic_text(""),
					diagnostic_text(row.claim_reference),
					diagnostic_text(row.chassis),
					diagnostic_text(preview_gap_action(row)),
				])
			);
		dialog.fields_dict.preview.$wrapper.html(`
			<p><strong>${__("Status")}:</strong> ${diagnostic_text(preview_status_label(payload.status || "failed"))}</p>
			<p><strong>${__("Import readiness")}:</strong> ${diagnostic_text(
				preview_status_label(payload.import_readiness || "unknown")
			)}</p>
			<p>${diagnostic_text(payload.guarantee || "")}</p>
			<p><strong>${__("Dealer")}:</strong> ${diagnostic_text(payload.dealer)}
				· <strong>${__("Remote URL")}:</strong> ${diagnostic_text(payload.remote_url)}</p>
			<p>${filters}</p>
			${truncated}
			<h5>${__("Summary")}</h5>
			<p>${__("Rows")}: ${diagnostic_text(summary.total_rows)}
				· ${__("Deliveries")}: ${diagnostic_text(summary.delivery_count)}
				· ${__("Claims")}: ${diagnostic_text(summary.claim_count)}
				· ${__("Ready")}: ${diagnostic_text(summary.ready_for_import)}
				· ${__("Ready after dependency")}: ${diagnostic_text(summary.ready_after_dependency)}
				· ${__("Already imported")}: ${diagnostic_text(summary.already_imported)}
				· ${__("Blocked deliveries")}: ${diagnostic_text(summary.blocked_deliveries)}
				· ${__("Blocked claims")}: ${diagnostic_text(summary.blocked_claims)}</p>
			<h5>${__("Vehicle Deliveries")}</h5>
			${preview_table(
				[
					__("Remote Reference"),
					__("Make"),
					__("Chassis"),
					__("Delivery Date"),
					__("Make Exists"),
					__("Appointment Valid"),
					__("Import Status"),
					__("Blocking Reason"),
				],
				shown_deliveries.map((row) => [
					diagnostic_text(row.document_reference),
					diagnostic_text(row.make),
					diagnostic_text(row.chassis),
					diagnostic_text(row.delivery_date),
					diagnostic_text(row.checks && row.checks.make_exists ? __("Yes") : __("No")),
					diagnostic_text(row.checks && row.checks.appointment_covers_delivery_date ? __("Yes") : __("No")),
					diagnostic_text(preview_status_label(row.import_status)),
					preview_reason(row) || preview_local_link("retail-delivery-report", row.existing_local_document),
				])
			)}
			<h5>${__("Warranty Claims")}</h5>
			${preview_table(
				[
					__("Remote Reference"),
					__("Chassis"),
					__("Failure Date"),
					__("Matching Remote Delivery"),
					__("Matching Local Delivery"),
					__("Dependency Status"),
					__("Import Status"),
					__("Blocking Reason"),
				],
				shown_claims.map((row) => [
					diagnostic_text(row.document_reference),
					diagnostic_text(row.chassis),
					diagnostic_text(row.failure_date),
					diagnostic_text((row.remote_delivery_references || []).join(", ")),
					(row.local_delivery_references || [])
						.map((name) => preview_local_link("retail-delivery-report", name))
						.join(", "),
					diagnostic_text(row.checks && row.checks.dependency_ready ? __("Ready") : __("Blocked")),
					diagnostic_text(preview_status_label(row.import_status)),
					preview_reason(row),
				])
			)}
			<h5>${__("Master Data Gaps")}</h5>
			${preview_table(
				[
					__("Gap Type"),
					__("Make"),
					__("Affected Records"),
					__("Required Date Coverage"),
					__("Recommended Action"),
				],
				gap_rows
			)}
			<h5>${__("Recommendations")}</h5>
			<ul>${
				(payload.recommendations || [])
					.map((row) => `<li>${diagnostic_text(row)}</li>`)
					.join("") || `<li>${diagnostic_text(__("None"))}</li>`
			}</ul>
			<h5>${__("Findings")}</h5>
			<ul>${
				(payload.findings || [])
					.map((row) => `<li>${diagnostic_text(row && row.message)}</li>`)
					.join("") || `<li>${diagnostic_text(__("None"))}</li>`
			}</ul>
		`);
		dialog.fields_dict.preview.$wrapper.find(".preview-filter").on("click", function () {
			filter_name = this.getAttribute("data-filter") || "all";
			render();
		});
	}

	dialog.show();
	render();
}

function retrieve_remote_export(frm) {
	if (frm._retrieving_remote_export) {
		return;
	}
	if (frm.is_dirty()) {
		frappe.msgprint(__("Save the Dealer Connection before retrieving the remote export."));
		return;
	}
	frm._retrieving_remote_export = true;
	frm.call({
		method: "get_remote_export",
		doc: frm.doc,
		freeze: true,
		freeze_message: __("Retrieving remote export..."),
	})
		.then((response) => {
			show_remote_export_retrieval(response && response.message, frm);
		})
		.catch((error) => {
			const message =
				(error && (error.message || error._server_messages)) ||
				__("The remote export could not be retrieved.");
			frappe.msgprint({
				title: __("Retrieve Remote Export"),
				message: frappe.utils.escape_html(String(message)),
				indicator: "red",
			});
		})
		.always(() => {
			frm._retrieving_remote_export = false;
		});
}

function show_remote_export_retrieval(result, frm) {
	const payload = result || {};
	const summary = payload.summary || {};
	const validation = payload.validation || {};
	const source = payload.payload == null ? "" : JSON.stringify(payload.payload, null, 2);
	const findings = (payload.findings || [])
		.map((row) => `<li>${diagnostic_text(row && row.message)}</li>`)
		.join("");
	const dialog = new frappe.ui.Dialog({
		title: __("Retrieve Remote Export"),
		size: "large",
		fields: [
			{
				fieldtype: "HTML",
				fieldname: "retrieval",
				options: `
					<p><strong>${__("Status")}:</strong> ${diagnostic_text(payload.status || "failed")}</p>
					<p>${diagnostic_text(payload.guarantee || "")}</p>
					<p>${diagnostic_text(payload.hash_note || "")}</p>
					<p><strong>${__("Dealer")}:</strong> ${diagnostic_text(payload.dealer)}
						· <strong>${__("Remote URL")}:</strong> ${diagnostic_text(payload.remote_url)}</p>
					<p><strong>${__("Site Identifier")}:</strong> ${diagnostic_text(payload.site_identifier)}
						· <strong>${__("Dealer Code")}:</strong> ${diagnostic_text(payload.dealer_code)}</p>
					<p><strong>${__("Deliveries")}:</strong> ${diagnostic_text(summary.delivery_count)}
						· <strong>${__("Claims")}:</strong> ${diagnostic_text(summary.claim_count)}
						· <strong>${__("Rows")}:</strong> ${diagnostic_text(summary.total_rows)}</p>
					<p><strong>${__("Site matches")}:</strong> ${diagnostic_text(validation.site_matches)}
						· <strong>${__("Dealer matches")}:</strong> ${diagnostic_text(validation.dealer_matches)}
						· <strong>${__("Contract valid")}:</strong> ${diagnostic_text(validation.contract_valid)}</p>
					<p><strong>${__("Duplicate references")}:</strong> ${diagnostic_text(
						validation.duplicate_references
					)}</p>
					<p><strong>${__("Draft rows")}:</strong> ${diagnostic_text(validation.draft_rows)}</p>
					<p><strong>${__("Payload hash")}:</strong> ${diagnostic_text(payload.payload_hash)}
						· ${diagnostic_text(payload.hash_algorithm || "")}</p>
					<p><strong>${__("Findings")}:</strong></p>
					<ul>${findings || `<li>${diagnostic_text(__("None"))}</li>`}</ul>
					<p><strong>${__("Source payload")}:</strong></p>
					<pre>${diagnostic_text(source)}</pre>
					<p><button type="button" class="btn btn-default btn-sm retrieve-diagnostics">${__(
						"Retrieve Remote Export Diagnostics"
					)}</button></p>
					<div class="retrieve-diagnostics-result"></div>
				`,
			},
		],
	});
	dialog.show();
	dialog.$wrapper.find(".retrieve-diagnostics").on("click", function () {
		retrieve_remote_export_diagnostics(frm, dialog);
	});
}

function retrieve_remote_export_diagnostics(frm, dialog) {
	if (frm._retrieving_remote_export_diagnostics) {
		return;
	}
	frm._retrieving_remote_export_diagnostics = true;
	frm.call({
		method: "get_remote_export_diagnostics",
		doc: frm.doc,
		freeze: true,
		freeze_message: __("Retrieving remote export diagnostics..."),
	})
		.then((response) => {
			const payload = (response && response.message) || {};
			const source = payload.payload == null ? "" : JSON.stringify(payload.payload, null, 2);
			const findings = (payload.findings || [])
				.map((row) => `<li>${diagnostic_text(row && row.message)}</li>`)
				.join("");
			dialog.fields_dict.retrieval.$wrapper.find(".retrieve-diagnostics-result").html(`
				<h5>${__("Diagnostics")}</h5>
				<p><strong>${__("Status")}:</strong> ${diagnostic_text(payload.status || "failed")}</p>
				<p>${diagnostic_text(payload.guarantee || "")}</p>
				<p><strong>${__("Payload hash")}:</strong> ${diagnostic_text(payload.payload_hash)}</p>
				<ul>${findings || `<li>${diagnostic_text(__("None"))}</li>`}</ul>
				<pre>${diagnostic_text(source)}</pre>
			`);
		})
		.catch((error) => {
			const message =
				(error && (error.message || error._server_messages)) ||
				__("The remote export diagnostics could not be retrieved.");
			dialog.fields_dict.retrieval.$wrapper.find(".retrieve-diagnostics-result").html(
				`<p>${frappe.utils.escape_html(String(message))}</p>`
			);
		})
		.always(() => {
			frm._retrieving_remote_export_diagnostics = false;
		});
}
