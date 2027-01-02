// Copyright (c) 2026, Team ERP and contributors
// For license information, please see license.txt

frappe.query_reports["IPT - Register TR Refund"] = {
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
			// Rentang kode staff, meniru seek startname / while staff <= endname
			// di tr_recap_reg.scx. Kosongkan keduanya untuk semua staff; isi sama
			// persis untuk satu staff saja.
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
			fieldname: "currency",
			label: __("Currency"),
			fieldtype: "Link",
			options: "Currency",
		},
		{
			fieldname: "status",
			label: __("Status"),
			fieldtype: "Select",
			// Kosong = Draft + Submitted, seperti tr_recap_reg.scx yang tidak
			// mengenal rekap batal.
			options: ["", "Draft", "Submitted", "Cancelled"],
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
				cmd: "tbs_indoprostime.tbs_indoprostime.report.ipt___register_tr_refund.ipt___register_tr_refund.export_xlsx",
				filters: report.get_filter_values(true),
			});
		});
	},

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);

		if (column.fieldname === "balance" && data && data.balance < 0) {
			value = `<span style="color:red">${value}</span>`;
		}
		if (column.fieldname === "status" && data && data.status === "Cancelled") {
			value = `<span style="color:red">${value}</span>`;
		}

		return value;
	},
};
