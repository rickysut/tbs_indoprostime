// Copyright (c) 2026, Team ERP and contributors
// For license information, please see license.txt

frappe.query_reports["IPT - PL Agent Report"] = {
	filters: [
		{
			fieldname: "from_date",
			label: __("From Date"),
			fieldtype: "Date",
			reqd: 1,
			default: frappe.datetime.month_start(),
		},
		{
			fieldname: "to_date",
			label: __("To Date"),
			fieldtype: "Date",
			reqd: 1,
			default: frappe.datetime.month_end(),
		},
		{
			fieldname: "division",
			label: __("Division"),
			fieldtype: "Link",
			options: "Division",
			// report ini hanya untuk dua divisi itu; dikunci juga di sisi server
			get_query: () => ({ filters: { name: ["in", ["SI", "SC"]] } }),
		},
		{
			fieldname: "branch",
			label: __("Branch"),
			fieldtype: "Link",
			options: "Branch",
		},
		{
			fieldname: "from_agent",
			label: __("From Agent"),
			fieldtype: "Link",
			options: "Business Partner",
		},
		{
			fieldname: "to_agent",
			label: __("To Agent"),
			fieldtype: "Link",
			options: "Business Partner",
		},
		{
			fieldname: "status",
			label: __("Data Selected"),
			fieldtype: "Select",
			options: ["", "Open", "Posted"],
		},
	],

	onload(report) {
		// Menu Export bawaan membuang kepala surat dan garis tabelnya.
		report.page.add_inner_button(__("Export Excel"), () => {
			open_url_post(frappe.request.url, {
				cmd: "tbs_indoprostime.tbs_indoprostime.report.ipt___pl_agent_report.ipt___pl_agent_report.export_xlsx",
				filters: report.get_filter_values(true),
			});
		});
	},

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);

		if (column.fieldname === "profit" && data) {
			const color = data.profit < 0 ? "red" : "green";
			value = `<span style="color:${color}">${value}</span>`;
		}
		return value;
	},
};
