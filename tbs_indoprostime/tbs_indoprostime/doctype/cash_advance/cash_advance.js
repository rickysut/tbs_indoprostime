frappe.ui.form.on("Cash Advance", {
	setup(frm) {
		frm.set_query("employee", () => ({ filters: { status: "Active" } }));
		frm.set_query("advance_account", () => account_query(frm, ["Cash", "Bank", ""]));
		frm.set_query("cash_account", () => account_query(frm, ["Cash", "Bank"]));
		frm.set_query("expense_account", "items", () => account_query(frm));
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

	refresh(frm) {
		if (frm.doc.docstatus === 1 && frm.doc.status !== "Closed") {
			frm.add_custom_button(__("Settlement"), () => {
				frappe.new_doc("Cash Advance Settlement", { cash_advance: frm.doc.name });
			});
		}
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);
	},
});

function account_query(frm, account_types) {
	const filters = { company: frm.doc.company, is_group: 0 };
	if (account_types) filters.account_type = ["in", account_types];
	return { filters };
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
