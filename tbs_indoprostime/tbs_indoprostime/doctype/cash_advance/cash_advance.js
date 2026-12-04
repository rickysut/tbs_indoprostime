frappe.ui.form.on("Cash Advance", {
	setup(frm) {
		frm.set_query("employee", () => ({ filters: { status: "Active" } }));
		frm.set_query("advance_account", () => account_query(frm, ["Cash", "Bank", ""]));
		frm.set_query("cash_account", () => account_query(frm, ["Cash", "Bank"]));
		frm.set_query("cost_center", () => ({
			filters: { company: frm.doc.company, is_group: 0 },
		}));
	},

	onload(frm) {
		if (frm.is_new() && !frm.doc.company) {
			frm.set_value("company", frappe.defaults.get_user_default("Company"));
		}
	},

	company(frm) {
		if (!frm.doc.company) return;
		frappe.db.get_value("Company", frm.doc.company, "default_currency").then(({ message }) => {
			if (message && !frm.doc.currency) frm.set_value("currency", message.default_currency);
		});
	},

	currency(frm) {
		set_exchange_rate(frm);
	},

	posting_date(frm) {
		set_exchange_rate(frm);
	},

	items_remove: calculate_total,

	refresh(frm) {
		if (frm.doc.docstatus === 1) {
			if (frm.doc.status !== "Completed") {
				frm.add_custom_button(__("New Settlement"), () => {
					frappe.new_doc("Cash Advance Settlement", { cash_advance: frm.doc.name });
				});
			}
			add_settlement_button(frm);
		}
		window.tbs_indoprostime?.gl_buttons?.apply(frm, {
			method: "tbs_indoprostime.tbs_indoprostime.doctype.cash_advance.cash_advance.get_gl_preview",
			date_field: "posting_date",
		});
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);
	},
});

frappe.ui.form.on("Cash Advance Item", {
	amount: calculate_total,
});

// Server menghitung ulang angka yang sama di validate(); ini cuma supaya
// Advance Amount & Balance ikut bergerak sebelum dokumen disimpan.
function calculate_total(frm) {
	const total = (frm.doc.items || []).reduce((sum, row) => sum + flt(row.amount), 0);
	frm.set_value("total_amount", total);
	frm.set_value("balance_amount", total - flt(frm.doc.settled_amount));
}

// Satu advance bisa punya beberapa settlement, jadi user yang memilih mau lihat yang mana
function add_settlement_button(frm) {
	frappe.db
		.get_list("Cash Advance Settlement", {
			filters: { cash_advance: frm.doc.name, docstatus: ["!=", 2] },
			fields: ["name", "posting_date", "total_settled", "docstatus"],
			order_by: "posting_date asc, name asc",
			limit: 100,
		})
		.then((rows) => {
			if (!rows.length) return;

			frm.add_custom_button(
				__("Settlement"),
				() => {
					if (rows.length === 1) {
						frappe.set_route("Form", "Cash Advance Settlement", rows[0].name);
						return;
					}
					pick_settlement(frm, rows);
				},
				__("View")
			);
		});
}

function pick_settlement(frm, rows) {
	const options = rows.map((row) => ({
		value: row.name,
		label: [
			row.name,
			frappe.datetime.str_to_user(row.posting_date),
			format_currency(row.total_settled, frm.doc.currency),
			row.docstatus === 0 ? __("Draft") : __("Submitted"),
		].join("  \u00b7  "),
	}));

	const dialog = new frappe.ui.Dialog({
		title: __("Select Settlement"),
		fields: [
			{
				fieldtype: "Select",
				fieldname: "settlement",
				label: __("Settlement"),
				options: options,
				default: options[0].value,
				reqd: 1,
			},
		],
		primary_action_label: __("Open"),
		primary_action({ settlement }) {
			dialog.hide();
			frappe.set_route("Form", "Cash Advance Settlement", settlement);
		},
	});
	dialog.show();
}

function account_query(frm, account_types) {
	return {
		filters: { company: frm.doc.company, is_group: 0, account_type: ["in", account_types] },
	};
}

function set_exchange_rate(frm) {
	if (!frm.doc.company || !frm.doc.currency) return;

	frappe.db.get_value("Company", frm.doc.company, "default_currency").then(({ message }) => {
		const company_currency = message && message.default_currency;
		if (!company_currency) return;
		if (frm.doc.currency === company_currency) {
			frm.set_value("conversion_rate", 1);
			return;
		}
		frappe.call({
			method: "erpnext.setup.utils.get_exchange_rate",
			args: {
				from_currency: frm.doc.currency,
				to_currency: company_currency,
				transaction_date: frm.doc.posting_date,
			},
			callback({ message: rate }) {
				if (rate) frm.set_value("conversion_rate", rate);
			},
		});
	});
}
