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


class CashAdvance(AccountsController):
	"""Uang muka kas untuk staff. Pertanggungjawabannya di Cash Advance Settlement."""

	def validate(self):
		validate_exchange_rate(self)
		self.cost_center = self.cost_center or get_default_cost_center(self.company)
		validate_account(self, self.advance_account, _("Advance Account"))
		validate_account(self, self.cash_account, _("Cash / Bank Account"))

		for row in self.items:
			if flt(row.amount) <= 0:
				frappe.throw(_("Row {0}: Amount must be greater than 0").format(row.idx))
			if row.expense_account:
				validate_account(self, row.expense_account, _("Row {0}: Expected Expense Account").format(row.idx))

		self.total_amount = sum(flt(row.amount) for row in self.items)
		self.settled_amount = 0
		self.balance_amount = self.total_amount
		self.status = "Draft"

	def before_submit(self):
		self.status = "Unsettled"

	def on_submit(self):
		base = base_amount(self, self.total_amount, self.precision("total_amount"))
		entries = [
			self.get_gl_dict(
				{
					"account": self.advance_account,
					"debit": base,
					"against": self.cash_account,
					"cost_center": self.cost_center,
				}
			),
			self.get_gl_dict(
				{
					"account": self.cash_account,
					"credit": base,
					"against": self.advance_account,
					"cost_center": self.cost_center,
				}
			),
		]
		make_gl_entries(entries)

	def before_cancel(self):
		settlement = frappe.db.get_value(
			"Cash Advance Settlement", {"cash_advance": self.name, "docstatus": 1}
		)
		if settlement:
			frappe.throw(_("Cancel settlement {0} first").format(settlement))
		self.status = "Cancelled"

	def on_cancel(self):
		super().on_cancel()
		self.ignore_linked_doctypes = ("GL Entry", "Cash Advance Settlement")
		reverse_gl_entries(self)


def update_cash_advance(name):
	"""Recalculate the settled amount and status of an advance from its submitted settlements."""
	advance = frappe.db.get_value(
		"Cash Advance", name, ["docstatus", "total_amount"], as_dict=True, for_update=True
	)
	rows = frappe.get_all(
		"Cash Advance Settlement",
		filters={"cash_advance": name, "docstatus": 1},
		fields=["total_settled", "close_advance"],
	)
	settled = sum(flt(row.total_settled) for row in rows)

	if advance.docstatus == 2:
		status = "Cancelled"
	elif advance.docstatus == 0:
		status = "Draft"
	elif any(row.close_advance for row in rows):
		status = "Closed"
	else:
		status = "Partly Settled" if settled else "Unsettled"

	# A closed advance has nothing left to account for: the difference went back through cash
	balance = 0 if status in ("Closed", "Cancelled") else flt(advance.total_amount) - settled

	frappe.db.set_value(
		"Cash Advance",
		name,
		{"settled_amount": settled, "balance_amount": balance, "status": status},
	)
