"""Logika bersama Giro dan Deposit Entry.

Dua dokumen ini punya siklus yang sama seperti di FoxPro (`ar_giro`, `ap_giro`,
`ar_deposit`, `ap_deposit`): dicatat dulu tanpa jurnal, lalu Clear waktu uangnya
masuk/keluar bank, lalu Apply ke invoice, dan untuk Deposit bisa Refund.

Jurnalnya mengikuti tahap yang sudah terlewati, sama seperti pola Temporary Receipt:
setiap kali tahapnya berubah semua jurnal dibalik lalu diposting ulang.
"""

import frappe
from erpnext.accounts.general_ledger import make_gl_entries
from erpnext.controllers.accounts_controller import AccountsController
from frappe import _
from frappe.utils import flt

from tbs_indoprostime.tbs_indoprostime.utils.accounting import (
	base_amount,
	get_company_currency,
	get_default_cost_center,
	reverse_gl_entries,
	validate_account,
	validate_exchange_rate,
)

PARTY_TYPE = {"Receive": "Customer", "Pay": "Supplier"}
INVOICE_TYPE = {"Receive": "Sales Invoice", "Pay": "Purchase Invoice"}
PARTY_FIELD = {"Sales Invoice": "customer", "Purchase Invoice": "supplier"}
PARTY_ACCOUNT_FIELD = {"Sales Invoice": "debit_to", "Purchase Invoice": "credit_to"}
PARTY_NAME_FIELD = {"Customer": "customer_name", "Supplier": "supplier_name"}


def party_type(entry_type):
	return PARTY_TYPE[entry_type]


def invoice_type(entry_type):
	return INVOICE_TYPE[entry_type]


def get_exchange_gain_loss_account(company):
	account = frappe.get_cached_value("Company", company, "exchange_gain_loss_account")
	if not account:
		frappe.throw(_("Set Exchange Gain / Loss Account in Company {0}").format(company))
	return account


def fill_references(doc):
	"""Periksa tiap baris alokasi terhadap invoice-nya dan isi kolom yang read only."""
	expected = invoice_type(doc.entry_type)
	seen = set()

	for row in doc.references:
		row.reference_doctype = expected
		if not row.reference_name:
			frappe.throw(_("Row {0}: Invoice is required").format(row.idx))
		if row.reference_name in seen:
			frappe.throw(_("Row {0}: {1} is listed twice").format(row.idx, row.reference_name))
		seen.add(row.reference_name)

		invoice = frappe.db.get_value(
			expected,
			row.reference_name,
			[
				"docstatus",
				"company",
				"currency",
				"conversion_rate",
				"grand_total",
				"outstanding_amount",
				PARTY_FIELD[expected],
				PARTY_ACCOUNT_FIELD[expected],
			],
			as_dict=True,
		)
		if not invoice:
			frappe.throw(_("Row {0}: {1} {2} not found").format(row.idx, expected, row.reference_name))
		if invoice.docstatus != 1:
			frappe.throw(_("Row {0}: {1} is not submitted").format(row.idx, row.reference_name))
		if invoice.company != doc.company:
			frappe.throw(_("Row {0}: {1} belongs to another company").format(row.idx, row.reference_name))
		if invoice.get(PARTY_FIELD[expected]) != doc.party:
			frappe.throw(
				_("Row {0}: {1} belongs to {2}, not {3}").format(
					row.idx, row.reference_name, invoice.get(PARTY_FIELD[expected]), doc.party
				)
			)
		if invoice.currency != doc.currency:
			frappe.throw(
				_("Row {0}: {1} is in {2}, this document is in {3}").format(
					row.idx, row.reference_name, invoice.currency, doc.currency
				)
			)

		row.total_amount = invoice.grand_total
		row.outstanding_amount = invoice.outstanding_amount
		row.exchange_rate = flt(invoice.conversion_rate) or 1
		row.party_account = invoice.get(PARTY_ACCOUNT_FIELD[expected])
		row.account_currency = frappe.get_cached_value("Account", row.party_account, "account_currency")

		if flt(row.allocated_amount) <= 0:
			frappe.throw(_("Row {0}: Allocated Amount must be greater than 0").format(row.idx))

		# yang sudah dijurnal dokumen ini sendiri sudah mengurangi outstanding invoice
		allowed = flt(invoice.outstanding_amount) + flt(row.allocated_posted)
		if flt(row.allocated_amount) > allowed + 0.005:
			frappe.throw(
				_("Row {0}: Allocated Amount {1} is more than the outstanding {2} of {3}").format(
					row.idx, flt(row.allocated_amount), allowed, row.reference_name
				)
			)


def build_clearing_entries(doc, remarks):
	"""Uang masuk/keluar bank: sisi bank, biaya bank, potongan lain, dan akun suspense."""
	receive = doc.entry_type == "Receive"
	precision = doc.precision("amount_net")

	bank = base_amount(doc, doc.amount_net, precision)
	charge = base_amount(doc, doc.bank_charge, precision)
	others = base_amount(doc, doc.other_charges, precision) if receive else 0
	# dihitung dari sisa supaya jurnalnya selalu balance walau ada pembulatan
	suspense = bank + charge - others if receive else bank - charge

	common = {"cost_center": doc.cost_center, "posting_date": doc.cleared_date, "remarks": remarks}
	entries = [
		doc.get_gl_dict(
			{
				**common,
				"account": doc.bank_account,
				"against": doc.suspense_account,
				"debit" if receive else "credit": bank,
			}
		)
	]

	if charge:
		entries.append(
			doc.get_gl_dict(
				{
					**common,
					"account": doc.charge_account,
					"against": doc.bank_account,
					"debit": charge,
				}
			)
		)

	if others:
		entries.append(
			doc.get_gl_dict(
				{
					**common,
					"account": doc.other_account,
					"against": doc.bank_account,
					"credit": others,
				}
			)
		)

	entries.append(
		doc.get_gl_dict(
			{
				**common,
				"account": doc.suspense_account,
				"against": doc.bank_account,
				"credit" if receive else "debit": suspense,
			}
		)
	)

	return entries


def build_apply_entries(doc, remarks):
	"""Lepas suspense ke piutang/hutang per invoice, selisih kurs ke akun selisih kurs."""
	receive = doc.entry_type == "Receive"
	precision = doc.precision("amount_net")
	entries = []

	for row in doc.references:
		allocated = flt(row.allocated_amount)
		base_doc = base_amount(doc, allocated, precision)
		# invoice dibukukan dengan kursnya sendiri, itu yang harus dilepas
		base_invoice = flt(allocated * flt(row.exchange_rate), precision)

		common = {
			"cost_center": doc.cost_center,
			"posting_date": doc.applied_date,
			"remarks": row.remarks or remarks,
		}

		party_side = "credit" if receive else "debit"
		party_args = {
			**common,
			"account": row.party_account,
			"party_type": doc.party_type,
			"party": doc.party,
			"against": doc.suspense_account,
			"against_voucher_type": row.reference_doctype,
			"against_voucher": row.reference_name,
			party_side: base_invoice,
		}
		if row.account_currency and row.account_currency != get_company_currency(doc.company):
			party_args[f"{party_side}_in_account_currency"] = allocated
		entries.append(doc.get_gl_dict(party_args))

		entries.append(
			doc.get_gl_dict(
				{
					**common,
					"account": doc.suspense_account,
					"against": row.party_account,
					"debit" if receive else "credit": base_doc,
				}
			)
		)

		difference = flt(base_invoice - base_doc, precision)
		if difference:
			entries.append(
				doc.get_gl_dict(
					{
						**common,
						"account": get_exchange_gain_loss_account(doc.company),
						"against": row.party_account,
						"debit" if (difference > 0) == receive else "credit": abs(difference),
					}
				)
			)

	return entries


class ClearingDocument(AccountsController):
	"""Induk Giro dan Deposit Entry: siklus Clear, Apply, dan jurnalnya."""

	refundable = False

	def validate(self):
		validate_exchange_rate(self)
		self.party_type = party_type(self.entry_type)
		self.set_party_name()
		self.cost_center = self.cost_center or get_default_cost_center(self.company)
		self.validate_accounts()
		self.set_amounts()
		if not self.get("cleared_date"):
			self.status = "Draft"

	def set_party_name(self):
		if not self.party:
			frappe.throw(_("{0} is required").format(_(self.party_type)))
		self.party_name = frappe.db.get_value(
			self.party_type, self.party, PARTY_NAME_FIELD[self.party_type]
		)

	def validate_accounts(self):
		validate_account(self, self.bank_account, _("Bank Account"))
		validate_account(self, self.suspense_account, _("Suspense Account"))
		if flt(self.bank_charge):
			validate_account(self, self.charge_account, _("Bank Charge Account"))
		if flt(self.other_charges):
			validate_account(self, self.other_account, _("Other Charges Account"))
		if flt(self.get("refund_amount")):
			validate_account(self, self.get("refund_account"), _("Refund Account"))

	def set_amounts(self):
		if flt(self.amount_net) <= 0:
			frappe.throw(_("Amount must be greater than 0"))
		if self.entry_type == "Pay":
			self.other_charges = 0
			self.instrument_amount = flt(self.amount_net) - flt(self.bank_charge)
		else:
			self.instrument_amount = (
				flt(self.amount_net) + flt(self.bank_charge) - flt(self.other_charges)
			)
		if flt(self.instrument_amount) <= 0:
			frappe.throw(_("Bank Charge and Other Charges cannot exceed the Amount"))

		fill_references(self)
		self.allocated_amount = sum(flt(row.allocated_amount) for row in self.references)
		self.balance = (
			flt(self.instrument_amount) - flt(self.allocated_amount) - flt(self.get("refund_amount"))
		)
		if flt(self.balance) < -0.005:
			frappe.throw(
				_("Allocated {0} plus Refund is more than {1}").format(
					flt(self.allocated_amount), flt(self.instrument_amount)
				)
			)

	def before_submit(self):
		if self.references:
			frappe.throw(_("Apply to invoices only after the document has been cleared"))
		self.status = "Outstanding"

	def before_update_after_submit(self):
		self.validate_stage_order()
		validate_exchange_rate(self)
		self.validate_accounts()
		self.set_amounts()
		self.set_status()

	def validate_stage_order(self):
		if self.applied_date and not self.cleared_date:
			frappe.throw(_("Clear the document before applying it to invoices"))
		if self.references and not self.cleared_date:
			frappe.throw(_("Clear the document before applying it to invoices"))
		if self.applied_date and not self.references:
			frappe.throw(_("Add at least one invoice to apply"))
		if self.get("refund_date") and not self.cleared_date:
			frappe.throw(_("Clear the document before refunding"))
		if self.get("refund_date") and not flt(self.get("refund_amount")):
			frappe.throw(_("Refund Amount is required"))

	def set_status(self):
		if self.docstatus == 2:
			self.status = "Void"
		elif not self.cleared_date:
			self.status = "Outstanding"
		elif not self.applied_date and not self.get("refund_date"):
			self.status = "Cleared"
		elif flt(self.balance) <= 0.005:
			self.status = "Applied"
		else:
			self.status = "Partly Applied"

	def on_update_after_submit(self):
		self.sync_gl_entries()

	def before_cancel(self):
		self.status = "Void"

	def on_cancel(self):
		super().on_cancel()
		self.ignore_linked_doctypes = ("GL Entry", "Payment Ledger Entry")
		self.sync_gl_entries()

	def get_gl_state(self):
		"""Tahap mana saja yang sudah punya jurnal."""
		if self.docstatus == 2:
			return ""
		parts = []
		if self.cleared_date:
			parts.append("cleared")
		if self.applied_date and self.references:
			parts.append("applied")
		if self.refundable and self.get("refund_date") and flt(self.get("refund_amount")):
			parts.append("refund")
		return "+".join(parts)

	def sync_gl_entries(self):
		"""Balik semua jurnal lalu posting ulang sesuai tahap sekarang."""
		state = self.get_gl_state()
		signature = f"{state}|{flt(self.allocated_amount)}|{flt(self.get('refund_amount'))}"
		if signature == (self.gl_state or ""):
			return

		if self.gl_state:
			reverse_gl_entries(self)

		entries = self.build_gl_entries(state)
		if entries:
			# tanpa merge: baris Clear dan baris Apply punya tanggal posting berbeda,
			# dan posting_date bukan bagian dari kunci merge ERPNext
			make_gl_entries(entries, merge_entries=False)

		self.db_set("gl_state", signature if state else "", update_modified=False)
		self.stamp_posted_allocations("applied" in state)

	def stamp_posted_allocations(self, applied):
		"""Simpan alokasi yang sudah masuk jurnal, dipakai saat validasi ulang."""
		for row in self.references:
			posted = flt(row.allocated_amount) if applied else 0
			if flt(row.allocated_posted) != posted:
				row.db_set("allocated_posted", posted, update_modified=False)

	def build_gl_entries(self, state):
		if not state:
			return []

		remarks = self.get_remarks()
		entries = []
		if "cleared" in state:
			entries += build_clearing_entries(self, remarks)
		if "applied" in state:
			entries += build_apply_entries(self, remarks)
		if "refund" in state:
			entries += self.build_refund_entries(remarks)
		return entries

	def build_refund_entries(self, remarks):
		receive = self.entry_type == "Receive"
		amount = base_amount(self, self.refund_amount, self.precision("amount_net"))
		common = {
			"cost_center": self.cost_center,
			"posting_date": self.refund_date,
			"remarks": remarks,
		}
		return [
			self.get_gl_dict(
				{
					**common,
					"account": self.suspense_account,
					"against": self.refund_account,
					"debit" if receive else "credit": amount,
				}
			),
			self.get_gl_dict(
				{
					**common,
					"account": self.refund_account,
					"against": self.suspense_account,
					"credit" if receive else "debit": amount,
				}
			),
		]

	def build_preview_entries(self):
		"""Jurnal tahap Clear untuk tombol GL Preview, belum ditulis ke GL.

		Dokumen ini tidak menjurnal apa pun saat submit, jadi yang dipratinjau adalah
		jurnal yang akan terbentuk saat Clear. Tanggalnya pakai Entry Date kalau
		Cleared Date belum diisi.
		"""
		if not self.cleared_date:
			self.cleared_date = self.posting_date
		return build_clearing_entries(self, self.get_remarks())

	def get_remarks(self):
		return self.remarks or _("{0} {1} for {2}").format(
			_(self.doctype), self.name, self.party_name or self.party
		)


@frappe.whitelist()
def get_outstanding_invoices(entry_type, party, company, currency):
	"""Invoice yang masih punya outstanding untuk tombol Get Outstanding Invoices."""
	doctype = invoice_type(entry_type)
	frappe.has_permission(doctype, throw=True)

	invoices = frappe.get_all(
		doctype,
		filters={
			PARTY_FIELD[doctype]: party,
			"company": company,
			"currency": currency,
			"docstatus": 1,
			"outstanding_amount": [">", 0],
		},
		fields=["name", "posting_date", "grand_total", "outstanding_amount", "conversion_rate"],
		order_by="posting_date asc, name asc",
		limit=200,
	)
	for invoice in invoices:
		invoice["reference_doctype"] = doctype
	return invoices
