frappe.pages["captured-drafts"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Captured Drafts"),
		single_column: true,
	});
	page.captured_drafts = new CapturedDraftsQueue(page);
};

frappe.pages["captured-drafts"].on_page_show = function (wrapper) {
	wrapper.page.captured_drafts.refresh();
};

class CapturedDraftsQueue {
	constructor(page) {
		this.page = page;
		this.body = $('<div class="captured-drafts-queue"></div>').appendTo(page.body);
		this.page.set_primary_action(__("Submit Selected"), () => this.submit_selected());
		this.page.add_inner_button(__("Refresh"), () => this.refresh());
	}

	refresh() {
		frappe.call({
			method: "autods_principal.dealer_mgt.captured.list_captured_drafts",
			callback: (r) => this.render(r.message || []),
		});
	}

	render(rows) {
		this.rows = rows;
		if (!rows.length) {
			this.body.html(`<p class="text-muted">${__("No captured drafts.")}</p>`);
			return;
		}
		const lines = rows
			.map((row, index) => {
				const submit = row.can_submit
					? `<button class="btn btn-xs btn-primary" data-submit="${index}">${__("Submit")}</button>`
					: "";
				const check = row.can_submit
					? `<input type="checkbox" data-select="${index}">`
					: "";
				return `<tr>
					<td>${check}</td>
					<td>${frappe.utils.escape_html(row.fact)}</td>
					<td><a href="/desk/${frappe.router.slug(row.doctype)}/${encodeURIComponent(row.name)}">${frappe.utils.escape_html(row.name)}</a></td>
					<td>${frappe.utils.escape_html(row.dealer || "")}</td>
					<td>${frappe.utils.escape_html(row.chassis || "")}</td>
					<td>${frappe.utils.escape_html(row.source || "")}</td>
					<td>${frappe.utils.escape_html(row.fact_date || "")}</td>
					<td>${frappe.utils.escape_html(row.delivery || "")}</td>
					<td>${submit}</td>
				</tr>`;
			})
			.join("");
		this.body.html(`
			<p class="text-muted">${__(
				"Hourly pull, webhook receive, AutoDS Export, and Intake Batch insert these drafts. Submit a delivery in Dealers, then submit the matching claim in Support."
			)}</p>
			<table class="table table-bordered">
				<thead>
					<tr>
						<th></th>
						<th>${__("Fact")}</th>
						<th>${__("Name")}</th>
						<th>${__("Dealer")}</th>
						<th>${__("Chassis")}</th>
						<th>${__("Source")}</th>
						<th>${__("Date")}</th>
						<th>${__("Delivery")}</th>
						<th></th>
					</tr>
				</thead>
				<tbody>${lines}</tbody>
			</table>
		`);
		this.body.find("[data-submit]").on("click", (event) => {
			const row = this.rows[$(event.currentTarget).data("submit")];
			this.submit_rows([{ doctype: row.doctype, name: row.name }]);
		});
	}

	submit_selected() {
		const selected = [];
		this.body.find("[data-select]:checked").each((_, input) => {
			const row = this.rows[$(input).data("select")];
			selected.push({ doctype: row.doctype, name: row.name });
		});
		if (!selected.length) {
			frappe.msgprint(__("Select at least one draft."));
			return;
		}
		this.submit_rows(selected);
	}

	submit_rows(rows) {
		frappe.call({
			method: "autods_principal.dealer_mgt.captured.submit_captured_drafts",
			args: { rows },
			callback: (r) => {
				const failed = (r.message || []).filter((item) => item.error);
				if (failed.length) {
					frappe.msgprint(failed.map((item) => `${item.name}: ${item.error}`).join("<br>"));
				}
				this.refresh();
			},
		});
	}
}
