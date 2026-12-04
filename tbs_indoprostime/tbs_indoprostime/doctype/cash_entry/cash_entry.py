"""Kas masuk dan kas keluar langsung: satu akun kas melawan beberapa baris akun."""

import frappe
from erpnext.accounts.general_ledger import make_gl_entries
from erpnext.controllers.accounts_controller import AccountsController
from frappe import _
from frappe.utils import flt

from tbs_indoprostime.tbs_indoprostime.doctype.console_entry.console_entry import (
	get_project_and_cost_center_by_division,
)
from tbs_indoprostime.tbs_indoprostime.utils.accounting import (
	base_amount,
	get_company_currency,
	get_default_cost_center,
	reverse_gl_entries,
	validate_account,
	validate_exchange_rate,
)

SERIES = {"Pay": "CP-.YYYY.-.#####", "Receive": "CR-.YYYY.-.#####"}


class CashEntry(AccountsController):
	def before_naming(self):
		# before_naming jalan sebelum cek mandatory, dan Series sudah read only di form
		if not self.entry_type:
			frappe.throw(_("Type is required"))
		self.naming_series = SERIES[self.entry_type]

	def validate(self):
		if self.naming_series != SERIES[self.entry_type]:
			frappe.throw(
				_("Type cannot be changed, the number {0} belongs to a {1} entry").format(
					self.name, _(self.other_type())
				)
			)

		validate_exchange_rate(self)
		self.validate_voucher_no()
		self.set_project_and_cost_center()
		validate_account(self, self.cash_account, _("Cash / Bank Account"))
		self.validate_cash_account_currency()

		for row in self.items:
			if flt(row.amount) <= 0:
				frappe.throw(_("Row {0}: Amount must be greater than 0").format(row.idx))
			validate_account(self, row.account, _("Row {0}: Account").format(row.idx))
			if row.account == self.cash_account:
				frappe.throw(_("Row {0}: Account is the same as the Cash / Bank Account").format(row.idx))

		self.total_amount = sum(flt(row.amount) for row in self.items)
		self.base_total_amount = base_amount(self, self.total_amount, self.precision("base_total_amount"))
		if self.staff and not self.person_name:
			self.person_name = frappe.db.get_value("Employee", self.staff, "employee_name")

	def on_submit(self):
		make_gl_entries(self.build_gl_entries())

	def on_cancel(self):
		super().on_cancel()
		self.ignore_linked_doctypes = ("GL Entry", "Sales Order")
		reverse_gl_entries(self)

	def other_type(self):
		return "Receive" if self.entry_type == "Pay" else "Pay"

	def validate_voucher_no(self):
		"""Nomor voucher fisik tidak boleh dipakai dua kali. Yang dibatalkan dilewati
		supaya amend tetap bisa memakai nomor voucher yang sama."""
		if not self.voucher_no:
			return

		duplicate = frappe.db.get_value(
			"Cash Entry",
			{
				"voucher_no": self.voucher_no,
				"company": self.company,
				"name": ("!=", self.name),
				"docstatus": ("<", 2),
			},
		)
		if duplicate:
			frappe.throw(
				_("Voucher No {0} is already used in {1}").format(self.voucher_no, duplicate),
				title=_("Duplicate Voucher No"),
			)

	def set_project_and_cost_center(self):
		"""Cost Center ikut Sales Order di Job No, lalu Project milik Division, terakhir default perusahaan."""
		if not self.job_no:
			# fetch_from hanya mengisi, tidak mengosongkan saat Job No dihapus
			self.project = None
		if self.job_no:
			self.cost_center = frappe.db.get_value("Sales Order", self.job_no, "cost_center")
		if not self.cost_center and self.division:
			self.cost_center = get_project_and_cost_center_by_division(self.division)[1]
		self.cost_center = self.cost_center or get_default_cost_center(self.company)

	def validate_cash_account_currency(self):
		"""Padanan valas.glcash di FoxPro: tiap mata uang punya akun kasnya sendiri."""
		if self.currency == get_company_currency(self.company):
			return

		account_currency = frappe.db.get_value("Account", self.cash_account, "account_currency")
		if account_currency != self.currency:
			frappe.throw(
				_("Cash / Bank Account {0} is in {1}. A {2} entry needs a {2} account.").format(
					self.cash_account, account_currency, self.currency
				)
			)

	def get_remarks(self):
		"""Padanan journal.ref_no di FoxPro: nomor voucher ikut terbawa ke GL."""
		remarks = self.remarks or _("Cash Entry {0}").format(self.name)
		if self.voucher_no:
			remarks = "{0} ({1})".format(remarks, _("Voucher {0}").format(self.voucher_no))
		return remarks

	def build_gl_entries(self):
		"""Pay: cash is credited and the rows are debited. Receive is the other way round."""
		precision = self.precision("total_amount")
		remarks = self.get_remarks()
		is_payment = self.entry_type == "Pay"
		cash_side = "credit" if is_payment else "debit"
		row_side = "debit" if is_payment else "credit"

		entries = [
			self.get_gl_dict(
				{
					"posting_date": self.posting_date,
					"account": row.account,
					row_side: base_amount(self, row.amount, precision),
					"against": self.cash_account,
					"cost_center": self.cost_center,
					"remarks": row.description or remarks,
				}
			)
			for row in self.items
		]

		entries.append(
			self.get_gl_dict(
				{
					"posting_date": self.posting_date,
					"account": self.cash_account,
					cash_side: base_amount(self, self.total_amount, precision),
					"against": ", ".join(sorted({row.account for row in self.items})),
					"cost_center": self.cost_center,
					"remarks": remarks,
				}
			)
		)
		return entries


@frappe.whitelist()
def get_gl_preview(name):
	"""Jurnal yang akan terbentuk saat Cash Entry disubmit, tanpa menulis ke GL."""
	doc = frappe.get_doc("Cash Entry", name)
	doc.check_permission("read")
	return doc.build_gl_entries()
