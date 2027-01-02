// Copyright (c) 2026, Team ERP and contributors
// For license information, please see license.txt

frappe.query_reports["IPT - Register Temporary Receipt"] = {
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
			// Rentang kode staff, meniru seek startname / while staff <= endname
			// di tr_reg.scx. Kosong keduanya = semua staff; isi sama persis = satu staff.
			fieldname: "staff_from",
			label: __("Staff From"),
			fieldtype: "Link",
			options: "Employee",
		},
		{
			fieldname: "staff_to",
			label: __("Staff To"),
			fieldtype: "Link",
			options: "Employee",
		},
		{
			// "Start with TR no" / "End with TR no" di tr_reg.scx.
			fieldname: "tr_from",
			label: __("TR No From"),
			fieldtype: "Link",
			options: "Temporary Receipt",
		},
		{
			fieldname: "tr_to",
			label: __("TR No To"),
			fieldtype: "Link",
			options: "Temporary Receipt",
		},
		{
			fieldname: "tr_type",
			label: __("Type"),
			fieldtype: "Select",
			options: ["", "Other", "E-Toll"],
		},
		{
			fieldname: "status",
			label: __("Status"),
			fieldtype: "Select",
			// Open/Paid/With PV/Posted/Cancelled = enam kasus tr_reg.scx.
			// Paid, With PV, Posted dan Cancelled disaring memakai Paid Date.
			options: ["", "Open", "Paid", "With PV", "Posted", "Cancelled", "Void"],
		},
		{
			fieldname: "view",
			label: __("View"),
			fieldtype: "Select",
			options: ["Summary", "Detail"],
			default: "Summary",
		},
	],

	onload(report) {
		// Menu Export bawaan membuang kepala surat dan garis tabelnya.
		report.page.add_inner_button(__("Export Excel"), () => {
			open_url_post(frappe.request.url, {
				cmd: "tbs_indoprostime.tbs_indoprostime.report.ipt___register_temporary_receipt.ipt___register_temporary_receipt.export_xlsx",
				filters: report.get_filter_values(true),
			});
		});
	},

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);

		if (["balance", "item_balance"].includes(column.fieldname) && data) {
			const amount = data[column.fieldname];
			if (amount < 0) {
				value = `<span style="color:red">${value}</span>`;
			}
		}
		if (column.fieldname === "status" && data) {
			if (["Void", "Cancelled"].includes(data.status)) {
				value = `<span style="color:red">${value}</span>`;
			}
		}

		return value;
	},
};
