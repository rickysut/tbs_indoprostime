const CASH_ENTRY_SERIES = { Pay: "CP-.YYYY.-.#####", Receive: "CR-.YYYY.-.#####" };

frappe.ui.form.on("Cash Entry", {
	setup(frm) {
		frm.set_query("staff", () => ({ filters: { status: "Active" } }));
		frm.set_query("cash_account", () => {
			// Tiap mata uang punya akun kasnya sendiri, seperti valas.glcash di FoxPro
			const filters = {
				company: frm.doc.company,
				is_group: 0,
				account_type: ["in", ["Cash", "Bank"]],
			};
			if (frm.doc.currency) filters.account_currency = frm.doc.currency;
			return { filters };
		});
		frm.set_query("account", "items", () => ({
			filters: { company: frm.doc.company, is_group: 0 },
		}));
		frm.set_query("job_no", () => ({ filters: { docstatus: ["<", 2] } }));
	},

	onload(frm) {
		if (frm.is_new() && !frm.doc.company) {
			frm.set_value("company", frappe.defaults.get_user_default("Company"));
		}
	},

	refresh(frm) {
		apply_type(frm);
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);
		window.tbs_indoprostime?.gl_buttons?.apply(frm, {
			method: "tbs_indoprostime.tbs_indoprostime.doctype.cash_entry.cash_entry.get_gl_preview",
		});
		bind_live_total(frm);
	},

	entry_type(frm) {
		if (frm.is_new()) {
			frm.set_value("naming_series", CASH_ENTRY_SERIES[frm.doc.entry_type]);
		}
		apply_type(frm);
	},

	company(frm) {
		if (!frm.doc.company) return;
		const fields = ["default_currency", "default_cash_account", "default_bank_account"];
		frappe.db.get_value("Company", frm.doc.company, fields).then(({ message }) => {
			if (!message) return;
			if (!frm.doc.currency && message.default_currency) {
				frm.set_value("currency", message.default_currency);
			}
			// Padanan valas.glcash di FoxPro: akun kas terisi sendiri, tetap bisa diganti
			const cash_account = message.default_cash_account || message.default_bank_account;
			if (!frm.doc.cash_account && cash_account) {
				frm.set_value("cash_account", cash_account);
			}
		});
	},

	job_no(frm) {
		// Division, Branch dan Cost Center ikut Sales Order-nya
		if (!frm.doc.job_no) {
			frm.set_value({ division: "", branch: "", cost_center: "" });
			return;
		}
		const fields = ["custom_division", "custom_branch", "cost_center"];
		frappe.db.get_value("Sales Order", frm.doc.job_no, fields).then(({ message }) => {
			if (!message) return;
			frm.set_value({
				division: message.custom_division || "",
				branch: message.custom_branch || "",
			}).then(() => {
				if (message.cost_center) frm.set_value("cost_center", message.cost_center);
				else set_cost_center_from_division(frm);
			});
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
	conversion_rate: (frm) => calculate_total(frm),
});

// Frappe memicu kedua event ini dengan doctype anak, bukan parent
frappe.ui.form.on("Cash Entry Item", {
	amount: (frm) => calculate_total(frm),
	items_remove: (frm) => calculate_total(frm),
});

// Event `amount` baru menyala saat sel ditinggalkan. Ini membuat Total ikut
// bergerak sambil angkanya diketik, memakai nilai yang masih di dalam input.
function bind_live_total(frm) {
	const grid = frm.fields_dict.items && frm.fields_dict.items.grid;
	if (!grid || grid.tbs_live_total) return;
	grid.tbs_live_total = true;

	$(grid.wrapper).on("input", 'input[data-fieldname="amount"]', function () {
		calculate_total(frm, {
			docname: $(this).closest(".grid-row").attr("data-name"),
			amount: flt($(this).val()),
		});
	});
}

// Server menghitung ulang saat save; ini hanya supaya angkanya ikut bergerak di form
function calculate_total(frm, typing) {
	const total = (frm.doc.items || []).reduce(
		(sum, row) => sum + (typing && typing.docname === row.name ? typing.amount : flt(row.amount)),
		0
	);
	frm.set_value("total_amount", flt(total, precision("total_amount", frm.doc)));
	frm.set_value(
		"base_total_amount",
		flt(total * flt(frm.doc.conversion_rate), precision("base_total_amount", frm.doc))
	);
}

function apply_type(frm) {
	const is_payment = frm.doc.entry_type === "Pay";
	frm.set_df_property("person_name", "label", is_payment ? __("Pay To") : __("Received From"));
	frm.set_df_property("items", "label", is_payment ? __("Expenses") : __("Income / Accounts"));
	frm.page.set_indicator(
		is_payment ? __("Cash Out") : __("Cash In"),
		is_payment ? "orange" : "green"
	);
}

// Cadangan kalau Sales Order-nya sendiri belum punya Cost Center
function set_cost_center_from_division(frm) {
	if (!frm.doc.division) return;
	frappe.call({
		method: "tbs_indoprostime.tbs_indoprostime.overrides.sales_order.get_project_and_cost_center",
		args: { division: frm.doc.division },
		callback({ message }) {
			frm.set_value("cost_center", (message && message.cost_center) || "");
		},
	});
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
