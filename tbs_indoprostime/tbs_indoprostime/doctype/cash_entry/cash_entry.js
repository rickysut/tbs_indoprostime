const CASH_ENTRY_SERIES = { Pay: "CP-.YYYY.-.#####", Receive: "CR-.YYYY.-.#####" };

frappe.ui.form.on("Cash Entry", {
	setup(frm) {
		frm.set_query("staff", () => ({ filters: { status: "Active" } }));
		frm.set_query("cash_account", () => ({
			filters: { company: frm.doc.company, is_group: 0, account_type: ["in", ["Cash", "Bank"]] },
		}));
		frm.set_query("account", "items", () => ({
			filters: { company: frm.doc.company, is_group: 0 },
		}));
		const cost_center_query = () => ({ filters: { company: frm.doc.company, is_group: 0 } });
		frm.set_query("cost_center", cost_center_query);
		frm.set_query("cost_center", "items", cost_center_query);
		frm.set_query("job_no", () => {
			const filters = { docstatus: ["<", 2] };
			if (frm.doc.division) filters.custom_division = frm.doc.division;
			return { filters };
		});
	},

	onload(frm) {
		if (frm.is_new() && !frm.doc.company) {
			frm.set_value("company", frappe.defaults.get_user_default("Company"));
		}
	},

	refresh(frm) {
		apply_type(frm);
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);
	},

	entry_type(frm) {
		if (frm.is_new()) {
			frm.set_value("naming_series", CASH_ENTRY_SERIES[frm.doc.entry_type]);
		}
		apply_type(frm);
	},

	company(frm) {
		if (!frm.doc.company || frm.doc.currency) return;
		frappe.db.get_value("Company", frm.doc.company, "default_currency").then(({ message }) => {
			if (message) frm.set_value("currency", message.default_currency);
		});
	},

	staff(frm) {
		if (!frm.doc.staff) return;
		frappe.db.get_value("Employee", frm.doc.staff, "employee_name").then(({ message }) => {
			if (message) frm.set_value("person_name", message.employee_name);
		});
	},

	currency: set_exchange_rate,
	posting_date: set_exchange_rate,
});

function apply_type(frm) {
	const is_payment = frm.doc.entry_type === "Pay";
	frm.set_df_property("person_name", "label", is_payment ? __("Pay To") : __("Received From"));
	frm.set_df_property("items", "label", is_payment ? __("Expenses") : __("Income / Accounts"));
	frm.page.set_indicator(
		is_payment ? __("Cash Out") : __("Cash In"),
		is_payment ? "orange" : "green"
	);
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
