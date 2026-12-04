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
			# Draft belum mungkin punya settlement, jadi sisanya selalu penuh
			row.settled_amount = 0
			row.balance_amount = flt(row.amount)

		self.total_amount = sum(flt(row.amount) for row in self.items)
		self.settled_amount = 0
		self.balance_amount = self.total_amount
		self.status = "Draft"

	def before_submit(self):
		self.status = "Unsettled"

	def on_submit(self):
		make_gl_entries(self.build_gl_entries())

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

	def build_gl_entries(self):
		"""Uang muka jadi piutang staff di Advance Account, kas berkurang.
		Sama dengan pasangan GL Advance / GL Cash di form cash_advance FoxPro."""
		base = base_amount(self, self.total_amount, self.precision("total_amount"))
		return [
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
		status = "Completed"
	else:
		status = "Partly Settled" if settled else "Unsettled"

	# A closed advance has nothing left to account for: the difference went back through cash
	balance = 0 if status in ("Completed", "Cancelled") else flt(advance.total_amount) - settled

	frappe.db.set_value(
		"Cash Advance",
		name,
		{"settled_amount": settled, "balance_amount": balance, "status": status},
	)
	update_cash_advance_items(name, zero_balance=status in ("Completed", "Cancelled"))


def update_cash_advance_items(name, zero_balance=False):
	"""Isi Settled dan Balance tiap baris rencana dari settlement yang sudah submit."""
	rows = frappe.get_all("Cash Advance Item", filters={"parent": name}, fields=["name", "amount"])
	settled = get_settled_per_item([row.name for row in rows])

	for row in rows:
		done = flt(settled.get(row.name))
		frappe.db.set_value(
			"Cash Advance Item",
			row.name,
			{
				"settled_amount": done,
				"balance_amount": 0 if zero_balance else flt(row.amount) - done,
			},
		)


def get_settled_per_item(ca_details, exclude=None):
	"""Jumlah yang sudah dipertanggungjawabkan per baris Cash Advance, per nama baris."""
	ca_details = [detail for detail in ca_details if detail]
	if not ca_details:
		return {}

	filters = {"ca_detail": ("in", ca_details), "docstatus": 1}
	if exclude:
		filters["parent"] = ("!=", exclude)

	totals = {}
	for row in frappe.get_all(
		"Cash Advance Settlement Item", filters=filters, fields=["ca_detail", "amount"]
	):
		totals[row.ca_detail] = flt(totals.get(row.ca_detail)) + flt(row.amount)
	return totals


@frappe.whitelist()
def get_gl_preview(name):
	"""Jurnal yang akan terbentuk saat Cash Advance disubmit, tanpa menulis ke GL."""
	doc = frappe.get_doc("Cash Advance", name)
	doc.check_permission("read")
	return doc.build_gl_entries()
