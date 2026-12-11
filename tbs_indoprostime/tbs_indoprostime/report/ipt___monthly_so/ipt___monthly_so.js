// Copyright (c) 2026, Team ERP and contributors
// For license information, please see license.txt

frappe.query_reports["IPT - Monthly SO"] = {
	filters: [
		{
			// Report ini dikunci ke satu divisi: DIVISION = "SI" di
			// ipt___monthly_so.py. Filter ini hanya keterangan, tidak dipakai query.
			fieldname: "division",
			label: __("Division"),
			fieldtype: "Data",
			read_only: 1,
			default: "SEAFREIGHT IMPORT",
		},
		{
			fieldname: "customer",
			label: __("Customer"),
			fieldtype: "Link",
			options: "Customer",
			reqd: 1,
		},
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
			fieldname: "branch",
			label: __("Branch"),
			fieldtype: "Link",
			options: "Branch",
		},
		{
			fieldname: "status",
			label: __("Data Selected"),
			fieldtype: "Select",
			options: ["", "Open"],
		},
		{
			fieldname: "rate",
			label: __("Rate"),
			fieldtype: "Float",
			description: __("One rate for every foreign currency row. Empty uses the rate on each row."),
		},
		{
			fieldname: "title",
			label: __("Title"),
			fieldtype: "Data",
			default: __("MONTHLY REPORT"),
		},
		{
			fieldname: "ref_no",
			label: __("Ref No"),
			fieldtype: "Data",
		},
	],

	onload(report) {
		// Menu Export bawaan membuang kepala surat, grup, dan subtotal.
		report.page.add_inner_button(__("Export Excel"), () => {
			open_url_post(frappe.request.url, {
				cmd: "tbs_indoprostime.tbs_indoprostime.report.ipt___monthly_so.ipt___monthly_so.export_xlsx",
				filters: report.get_filter_values(true),
			});
		});
	},

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);

		if (column.fieldname === "profit_idr" && data) {
			const color = data.profit_idr < 0 ? "red" : "green";
			value = `<span style="color:${color}">${value}</span>`;
		}
		return value;
	},
};
