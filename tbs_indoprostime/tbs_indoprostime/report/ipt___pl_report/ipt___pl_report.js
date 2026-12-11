// Copyright (c) 2026, Team ERP and contributors
// For license information, please see license.txt

frappe.query_reports["IPT - PL Report"] = {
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
		},
		{
			fieldname: "branch",
			label: __("Branch"),
			fieldtype: "Link",
			options: "Branch",
		},
		{
			fieldname: "customer",
			label: __("Customer"),
			fieldtype: "Link",
			options: "Customer",
		},
		{
			fieldname: "status",
			label: __("Data Selected"),
			fieldtype: "Select",
			options: ["", "Open", "Posted"],
		},
		{
			fieldname: "group_by",
			label: __("Group By"),
			fieldtype: "Select",
			// Agent menggantikan P/L per Agent, Division menggantikan P/L Summary
			options: ["Customer Order", "Agent", "Division"],
			default: "Customer Order",
		},
		{
			fieldname: "sort_by",
			label: __("Sort By"),
			fieldtype: "Select",
			options: ["Date", "Number", "Customer"],
			default: "Date",
			depends_on: "eval:!doc.group_by || doc.group_by == 'Customer Order'",
		},
	],

	onload(report) {
		// Menu Export bawaan membuang kepala surat dan garis tabelnya.
		report.page.add_inner_button(__("Export Excel"), () => {
			open_url_post(frappe.request.url, {
				cmd: "tbs_indoprostime.tbs_indoprostime.report.ipt___pl_report.ipt___pl_report.export_xlsx",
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
