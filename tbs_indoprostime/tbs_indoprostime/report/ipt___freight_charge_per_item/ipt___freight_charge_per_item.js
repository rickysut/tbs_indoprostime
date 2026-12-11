// Copyright (c) 2026, Team ERP and contributors
// For license information, please see license.txt

frappe.query_reports["IPT - Freight Charge per Item"] = {
	filters: [
		{
			fieldname: "division",
			label: __("Division"),
			fieldtype: "Link",
			options: "Division",
			default: "AE",
		},
		{
			fieldname: "item",
			label: __("Cost Code"),
			fieldtype: "Link",
			options: "Item",
			reqd: 1,
			// daftar item dibatasi divisi yang dipilih, seperti
			// `use item ... set filter to divisi = pflag` di FoxPro
			get_query: () => {
				const division = frappe.query_report.get_filter_value("division");
				return division ? { filters: { custom_division: division } } : {};
			},
		},
		{
			fieldname: "from_date",
			label: __("ETD From"),
			fieldtype: "Date",
			reqd: 1,
			default: frappe.datetime.month_start(),
		},
		{
			fieldname: "to_date",
			label: __("ETD To"),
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
			fieldname: "from_master",
			label: __("From Master No"),
			fieldtype: "Data",
		},
		{
			fieldname: "to_master",
			label: __("To Master No"),
			fieldtype: "Data",
		},
		{
			fieldname: "freight",
			label: __("Freight Terms"),
			fieldtype: "Select",
			options: ["", "Prepaid", "Collect"],
		},
		{
			fieldname: "sort_by",
			label: __("Sort By"),
			fieldtype: "Select",
			options: ["Date", "MAWB"],
			default: "Date",
		},
		{
			fieldname: "title",
			label: __("Report Title"),
			fieldtype: "Data",
			default: __("CREDIT NOTE FOR FREIGHT CHARGE"),
		},
	],

	onload(report) {
		// Menu Export bawaan membuang kepala surat dan garis tabelnya.
		report.page.add_inner_button(__("Export Excel"), () => {
			open_url_post(frappe.request.url, {
				cmd: "tbs_indoprostime.tbs_indoprostime.report.ipt___freight_charge_per_item.ipt___freight_charge_per_item.export_xlsx",
				filters: report.get_filter_values(true),
			});
		});
	},
};
