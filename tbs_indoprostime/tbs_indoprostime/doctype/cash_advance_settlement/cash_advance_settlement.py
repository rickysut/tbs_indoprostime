import frappe
from erpnext.accounts.general_ledger import make_gl_entries
from erpnext.controllers.accounts_controller import AccountsController
from frappe import _
from frappe.utils import flt

from tbs_indoprostime.tbs_indoprostime.doctype.cash_advance.cash_advance import update_cash_advance
from tbs_indoprostime.tbs_indoprostime.utils.accounting import (
	base_amount,
	get_default_cost_center,
	reverse_gl_entries,
	validate_account,
	validate_exchange_rate,
)


class CashAdvanceSettlement(AccountsController):
	"""Pertanggungjawaban Cash Advance. Centang Close Advance untuk menyelesaikan sisanya lewat kas."""

	def validate(self):
		advance = self.get_advance()
		self.company = advance.company
		self.currency = advance.currency
		self.advance_account = advance.advance_account
		validate_exchange_rate(self)
		self.cost_center = self.cost_center or advance.cost_center or get_default_cost_center(self.company)

		for row in self.items:
			if flt(row.amount) <= 0:
				frappe.throw(_("Row {0}: Amount must be greater than 0").format(row.idx))
			validate_account(self, row.expense_account, _("Row {0}: Expense Account").format(row.idx))
			row.cost_center = row.cost_center or self.cost_center

		self.total_settled = sum(flt(row.amount) for row in self.items)
		self.advance_amount = advance.total_amount
		self.settled_before = self.get_settled_before()
		self.remaining_amount = (
			flt(self.advance_amount) - flt(self.settled_before) - flt(self.total_settled)
		)

		if self.remaining_amount < 0 and not self.close_advance:
			frappe.throw(
				_("Expenses exceed the advance by {0}. Tick Close Advance to settle the difference.").format(
					frappe.format_value(abs(self.remaining_amount), {"fieldtype": "Currency"})
				)
			)

		if self.close_advance and self.remaining_amount:
			if not self.cash_account:
				frappe.throw(_("Cash / Bank Account is required to close the advance"))
			validate_account(self, self.cash_account, _("Cash / Bank Account"))
		else:
			self.cash_account = None

	def on_submit(self):
		make_gl_entries(self.build_gl_entries())
		update_cash_advance(self.cash_advance)

	def before_cancel(self):
		status = frappe.db.get_value("Cash Advance", self.cash_advance, "status")
		if status == "Closed" and not self.close_advance:
			frappe.throw(
				_("Cancel the settlement that closed {0} first").format(self.cash_advance)
			)

	def on_cancel(self):
		super().on_cancel()
		self.ignore_linked_doctypes = ("GL Entry", "Cash Advance")
		reverse_gl_entries(self)
		update_cash_advance(self.cash_advance)

	def get_advance(self):
		"""Return the advance this settlement belongs to. Locks the row until commit."""
		advance = frappe.db.get_value(
			"Cash Advance",
			self.cash_advance,
			["docstatus", "company", "currency", "advance_account", "cost_center", "total_amount", "status"],
			as_dict=True,
			for_update=True,
		)
		if not advance:
			frappe.throw(_("Cash Advance {0} not found").format(self.cash_advance))
		if advance.docstatus != 1:
			frappe.throw(_("Cash Advance {0} is not submitted").format(self.cash_advance))
		if advance.status == "Closed" and not self.get_doc_before_save():
			frappe.throw(_("Cash Advance {0} is already closed").format(self.cash_advance))
		return advance

	def get_settled_before(self):
		rows = frappe.get_all(
			"Cash Advance Settlement",
			filters={
				"cash_advance": self.cash_advance,
				"docstatus": 1,
				"name": ("!=", self.name or ""),
			},
			pluck="total_settled",
		)
		return sum(flt(row) for row in rows)

	def build_gl_entries(self):
		entries = []
		for row in self.items:
			entries.append(
				self.get_gl_dict(
					{
						"account": row.expense_account,
						"debit": base_amount(self, row.amount, self.precision("total_settled")),
						"against": self.advance_account,
						"cost_center": row.cost_center,
						"remarks": row.description or self.remarks,
					}
				)
			)

		entries.append(
			self.get_gl_dict(
				{
					"account": self.advance_account,
					"credit": base_amount(self, self.total_settled, self.precision("total_settled")),
					"against": self.cash_advance,
					"cost_center": self.cost_center,
				}
			)
		)

		if self.close_advance and self.remaining_amount:
			base = base_amount(self, abs(self.remaining_amount), self.precision("total_settled"))
			# A positive remainder is cash coming back from the staff
			cash_side = "debit" if self.remaining_amount > 0 else "credit"
			advance_side = "credit" if self.remaining_amount > 0 else "debit"
			entries.append(
				self.get_gl_dict(
					{
						"account": self.cash_account,
						cash_side: base,
						"against": self.advance_account,
						"cost_center": self.cost_center,
					}
				)
			)
			entries.append(
				self.get_gl_dict(
					{
						"account": self.advance_account,
						advance_side: base,
						"against": self.cash_account,
						"cost_center": self.cost_center,
					}
				)
			)

		return entries


@frappe.whitelist()
def get_expected_expenses(cash_advance):
	"""Prefill the expenses with the plan written on the advance."""
	frappe.has_permission("Cash Advance Settlement", "write", throw=True)
	frappe.has_permission("Cash Advance", "read", doc=cash_advance, throw=True)

	rows = frappe.get_all(
		"Cash Advance Item",
		filters={"parent": cash_advance},
		fields=["description", "expense_account", "amount"],
		order_by="idx",
	)
	return [row for row in rows if row.expense_account]
