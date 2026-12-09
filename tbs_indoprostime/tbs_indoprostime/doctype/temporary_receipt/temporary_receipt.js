frappe.ui.form.on("Temporary Receipt", {
	setup(frm) {
		frm.set_query("sales_order", () => ({
			query: "tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt.sales_order_query",
			filters: { division: frm.doc.division, temporary_receipt: frm.doc.name },
		}));
		for (const fieldname of ["gl_cash", "gl_tr"]) {
			frm.set_query(fieldname, () => ({
				filters: { is_group: 0, company: frm.doc.company, account_type: ["in", ["Cash", "Bank"]] },
			}));
		}
		frm.set_query("cost_center", () => ({
			filters: { is_group: 0, company: frm.doc.company },
		}));
		frm.set_query("item_code", "items", () => {
			if (!frm.doc.sales_order) return {};
			return {
				query: "tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt.sales_order_item_query",
				filters: {
					sales_order: frm.doc.sales_order,
					temporary_receipt: frm.doc.name,
					currency: frm.doc.currency,
					exclude: (frm.doc.items || []).map((row) => row.item_code).filter(Boolean),
				},
			};
		});
	},

	refresh(frm) {
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);
		show_gl_preview(frm);
		show_accounting_ledger(frm);
		show_status_actions(frm);
	},

	onload(frm) {
		frm.ignore_doctypes_on_cancel_all = ["Sales Order"];
		if (frm.is_new() && !frm.doc.company) {
			frm.set_value("company", frappe.defaults.get_user_default("Company"));
		}
	},

	sales_order(frm) {
		frm.clear_table("items");
		frm.refresh_field("items");
		if (!frm.doc.sales_order) return;

		// Dipasang oleh tombol Create -> Temporary Receipt di form Sales Order:
		// hanya item yang dicentang user yang ditarik, dengan currency pilihannya.
		const picked = frm.__tr_so_details;
		const picked_currency = frm.__tr_currency;
		delete frm.__tr_so_details;
		delete frm.__tr_currency;

		frappe.call({
			method: "tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt.get_sales_order_data",
			args: {
				sales_order: frm.doc.sales_order,
				temporary_receipt: frm.doc.name,
				so_details: picked,
				currency: picked_currency,
			},
			callback({ message }) {
				if (!message) return;
				// Kurs ikut Sales Order, jadi auto-fetch dimatikan selama header di-set
				frm.__skip_exchange_rate = true;
				frm.set_value(message.header).finally(() => {
					frm.__skip_exchange_rate = false;
				});
				message.items.forEach((item) => frm.add_child("items", item));
				frm.refresh_field("items");
				calculate_totals(frm);
			},
		});
	},

	items_add: calculate_totals,
	items_remove: calculate_totals,
	items_delete: calculate_totals,
	currency: set_exchange_rate,
	transaction_date: set_exchange_rate,
});

// Totalnya dihitung ulang di server saat save (validate); ini supaya angkanya
// sudah benar di layar sebelum disimpan.
function calculate_totals(frm) {
	if (frm.doc.docstatus !== 0) return;

	const total_tr = (frm.doc.items || []).reduce((sum, row) => sum + flt(row.tr_cost), 0);
	frm.set_value("total_tr", total_tr);
	frm.set_value("balance", total_tr - flt(frm.doc.total_pv));
}

function set_exchange_rate(frm) {
	if (frm.__skip_exchange_rate) return;
	if (!frm.doc.company || !frm.doc.currency) return;

	frappe.db.get_value("Company", frm.doc.company, "default_currency").then(({ message }) => {
		const company_currency = message && message.default_currency;
		if (!company_currency) return;
		if (frm.doc.currency === company_currency) {
			frm.set_value("exchange_rate", 1);
			return;
		}
		frappe.call({
			method: "erpnext.setup.utils.get_exchange_rate",
			args: {
				from_currency: frm.doc.currency,
				to_currency: company_currency,
				transaction_date: frm.doc.transaction_date,
			},
			callback({ message: rate }) {
				if (rate && !frm.__skip_exchange_rate) frm.set_value("exchange_rate", rate);
			},
		});
	});
}

frappe.ui.form.on("Temporary Receipt Item", {
	tr_cost(frm) {
		calculate_totals(frm);
	},

	item_code(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!frm.doc.sales_order) return;
		// Item diganti: pasangan line SO lama tidak berlaku lagi
		row.so_detail = null;
		if (!row.item_code) return;

		frappe.call({
			method: "tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt.get_so_item",
			args: {
				sales_order: frm.doc.sales_order,
				item_code: row.item_code,
				temporary_receipt: frm.doc.name,
				currency: frm.doc.currency,
				exclude: (frm.doc.items || [])
					.filter((d) => d.name !== cdn)
					.map((d) => d.so_detail)
					.filter(Boolean),
			},
			callback({ message }) {
				if (!message) return;
				for (const [field, value] of Object.entries(message)) {
					frappe.model.set_value(cdt, cdn, field, value);
				}
			},
			error() {
				frappe.model.set_value(cdt, cdn, "item_code", null);
			},
		});
	},
});

// Draft: jurnal yang akan terbentuk saat TR dibayar
function show_gl_preview(frm) {
	if (frm.is_new() || frm.doc.docstatus !== 0) return;

	frm.add_custom_button(
		__("GL Preview"),
		() => {
			frappe.call({
				method: "tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt.get_gl_preview",
				args: { name: frm.doc.name },
				freeze: true,
				callback({ message }) {
					if (!message?.length) {
						frappe.msgprint(__("No journal entry for this TR yet"));
						return;
					}
					render_gl_preview(frm, message);
				},
			});
		},
		__("View")
	);
}

function render_gl_preview(frm, entries) {
	const currency = erpnext.get_currency(frm.doc.company);
	const money = (value) => format_currency(value, currency);
	const columns = [
		{ name: __("Posting Date"), editable: false, width: 110 },
		{ name: __("Account"), editable: false, width: 260 },
		{ name: __("Against"), editable: false, width: 260 },
		{ name: __("Debit"), editable: false, width: 130, align: "right", format: money },
		{ name: __("Credit"), editable: false, width: 130, align: "right", format: money },
	];
	const data = entries.map((row) => [
		frappe.datetime.str_to_user(row.posting_date) || "",
		row.account || "",
		row.against || "",
		flt(row.debit),
		flt(row.credit),
	]);

	const dialog = new frappe.ui.Dialog({
		title: __("GL Preview"),
		size: "extra-large",
		fields: [
			{ fieldtype: "HTML", fieldname: "preview" },
			{
				fieldtype: "HTML",
				fieldname: "note",
				options: `<p class="text-muted small">${__(
					"Preview only, nothing is posted until the TR is paid."
				)}</p>`,
			},
		],
	});

	dialog.show();
	// Lebar kolom baru bisa dihitung setelah dialog tampil
	setTimeout(() => {
		new frappe.DataTable(dialog.get_field("preview").wrapper, {
			columns,
			data,
			layout: "fluid",
			serialNoColumn: false,
			checkboxColumn: false,
			dynamicRowHeight: true,
			showTotalRow: true,
			disableReorderColumn: true,
			noDataMessage: __("No Data"),
		});
	}, 200);
}

// Submitted: jurnal yang benar-benar tercatat
function show_accounting_ledger(frm) {
	if (frm.doc.docstatus === 0) return;

	frm.add_custom_button(
		__("Accounting Ledger"),
		() => {
			frappe.route_options = {
				company: frm.doc.company,
				voucher_no: frm.doc.name,
				from_date: frm.doc.transaction_date,
				to_date: frappe.datetime.now_date(),
				show_cancelled_entries: frm.doc.docstatus === 2,
			};
			frappe.set_route("query-report", "General Ledger");
		},
		__("View")
	);
}

// Tanggal status read-only, diisi lewat aksi (tanggal hari ini)
const STATUS_ACTIONS = [
	{ action: "pay", label: "Pay", show: (d) => !d.paid_date },
	{
		action: "unpay",
		label: "Undo Pay",
		show: (d) => d.paid_date && !d.posted_date && !d.cancel_date && !flt(d.total_pv),
	},
	{
		action: "cancel",
		label: "Cancel Payment",
		show: (d) => d.paid_date && !d.cancel_date && !d.posted_date && !flt(d.total_pv),
	},
	{ action: "uncancel", label: "Undo Cancel Payment", show: (d) => d.cancel_date },
	{
		action: "post",
		label: "Post",
		show: (d) => d.paid_date && !d.posted_date && !d.cancel_date && flt(d.total_pv),
	},
	{ action: "unpost", label: "Undo Post", show: (d) => d.posted_date },
];

function show_status_actions(frm) {
	if (frm.doc.docstatus !== 1) return;

	for (const { action, label, show } of STATUS_ACTIONS) {
		if (!show(frm.doc)) continue;
		frm.add_custom_button(
			__(label),
			() => {
				frappe.call({
					method: "tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt.set_status_date",
					args: { name: frm.doc.name, action },
					freeze: true,
					callback({ message }) {
						frm.reload_doc().then(() => {
							frappe.show_alert({
								message: __("{0} done. TR is now {1}", [__(label), __(message)]),
								indicator: "green",
							});
						});
					},
				});
			},
			__("Status")
		);
	}
}
