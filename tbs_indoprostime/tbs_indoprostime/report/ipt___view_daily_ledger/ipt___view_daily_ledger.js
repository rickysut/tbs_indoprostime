// Copyright (c) 2026, Team ERP and contributors
// For license information, please see license.txt

frappe.query_reports["IPT - View Daily Ledger"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
			reqd: 1,
		},
		{
			fieldname: "from_date",
			label: __("From Date"),
			fieldtype: "Date",
			default: frappe.datetime.month_start(),
			reqd: 1,
		},
		{
			fieldname: "to_date",
			label: __("To Date"),
			fieldtype: "Date",
			default: frappe.datetime.month_end(),
			reqd: 1,
		},
		{
			fieldname: "account",
			label: __("Account"),
			fieldtype: "Link",
			options: "Account",
			get_query() {
				return { filters: { company: frappe.query_report.get_filter_value("company") } };
			},
		},
		{
			fieldname: "party_type",
			label: __("Party Type"),
			fieldtype: "Link",
			options: "Party Type",
		},
		{
			fieldname: "party",
			label: __("Party"),
			fieldtype: "Dynamic Link",
			options: "party_type",
		},
		{
			fieldname: "voucher_type",
			label: __("Voucher Type"),
			fieldtype: "Link",
			options: "DocType",
		},
		{
			fieldname: "staff",
			label: __("Staff"),
			fieldtype: "Link",
			options: "Employee",
		},
		{
			fieldname: "job_no",
			label: __("Job No"),
			fieldtype: "Data",
		},
	],

	onload(report) {
		// Tombol "Excell" di fview_gl_div.scx. Menu Export bawaan membuang kepala
		// surat dan garis tabelnya.
		report.page.add_inner_button(__("Export Excel"), () => {
			open_url_post(
				"/api/method/tbs_indoprostime.tbs_indoprostime.report.ipt___view_daily_ledger.ipt___view_daily_ledger.export_xlsx",
				{ filters: JSON.stringify(frappe.query_report.get_filter_values()) }
			);
		});
	},

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);

		if (data && data.is_opening) {
			value = `<span style="font-style:italic">${value}</span>`;
		} else if (column.fieldname === "balance" && data && data.balance < 0) {
			value = `<span style="color:red">${value}</span>`;
		}

		return value;
	},
};
