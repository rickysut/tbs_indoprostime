"""Kas masuk dan kas keluar langsung: satu akun kas melawan beberapa baris akun."""

import frappe
from erpnext.accounts.general_ledger import make_gl_entries
from erpnext.controllers.accounts_controller import AccountsController
from frappe import _
from frappe.utils import flt

from tbs_indoprostime.tbs_indoprostime.utils.accounting import (
	base_amount,
	get_default_cost_center,
	reverse_gl_entries,
	validate_account,
	validate_exchange_rate,
)

SERIES = {"Pay": "CP-.YYYY.-.#####", "Receive": "CR-.YYYY.-.#####"}


class CashEntry(AccountsController):
	def before_naming(self):
		self.naming_series = SERIES[self.entry_type]

	def validate(self):
		if self.naming_series != SERIES[self.entry_type]:
			frappe.throw(
				_("Type cannot be changed, the number {0} belongs to a {1} entry").format(
					self.name, _(self.other_type())
				)
			)

		validate_exchange_rate(self)
		self.cost_center = self.cost_center or get_default_cost_center(self.company)
		validate_account(self, self.cash_account, _("Cash / Bank Account"))

		for row in self.items:
			if flt(row.amount) <= 0:
				frappe.throw(_("Row {0}: Amount must be greater than 0").format(row.idx))
			validate_account(self, row.account, _("Row {0}: Account").format(row.idx))
			if row.account == self.cash_account:
				frappe.throw(_("Row {0}: Account is the same as the Cash / Bank Account").format(row.idx))
			row.cost_center = row.cost_center or self.cost_center

		self.total_amount = sum(flt(row.amount) for row in self.items)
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

	def build_gl_entries(self):
		"""Pay: cash is credited and the rows are debited. Receive is the other way round."""
		precision = self.precision("total_amount")
		remarks = self.remarks or _("Cash Entry {0}").format(self.name)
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
					"cost_center": row.cost_center,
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
