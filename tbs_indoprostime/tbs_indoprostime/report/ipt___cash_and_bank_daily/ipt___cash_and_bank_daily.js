// Copyright (c) 2026, Team ERP and contributors
// For license information, please see license.txt

frappe.query_reports["IPT - Cash and Bank Daily"] = {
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
			fieldname: "date",
			label: __("Date"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
			reqd: 1,
		},
		{
			fieldname: "account_usd",
			label: __("Account Number USD"),
			fieldtype: "Link",
			options: "Account",
			get_query() {
				return {
					filters: {
						company: frappe.query_report.get_filter_value("company"),
						is_group: 0,
					},
				};
			},
		},
		{
			fieldname: "account_idr",
			label: __("Account Number IDR"),
			fieldtype: "Link",
			options: "Account",
			get_query() {
				return {
					filters: {
						company: frappe.query_report.get_filter_value("company"),
						is_group: 0,
					},
				};
			},
		},
		{
			fieldname: "view",
			label: __("Report Form"),
			fieldtype: "Select",
			options: ["Summary", "Detail"],
			default: "Summary",
		},
		{
			fieldname: "show_zero",
			label: __("Show zero value account"),
			fieldtype: "Check",
			default: 0,
		},
	],

	onload(report) {
		// Pilihan "File" (export to XLS) di trial_daily_acc.scx.
		report.page.add_inner_button(__("Export Excel"), () => {
			open_url_post(
				"/api/method/tbs_indoprostime.tbs_indoprostime.report.ipt___cash_and_bank_daily.ipt___cash_and_bank_daily.export_xlsx",
				{ filters: JSON.stringify(frappe.query_report.get_filter_values()) }
			);
		});
	},

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);

		if (data && data.is_opening) {
			value = `<span style="font-style:italic">${value}</span>`;
		} else if (column.fieldname === "akhir" && data && data.akhir < 0) {
			value = `<span style="color:red">${value}</span>`;
		}

		return value;
	},
};
