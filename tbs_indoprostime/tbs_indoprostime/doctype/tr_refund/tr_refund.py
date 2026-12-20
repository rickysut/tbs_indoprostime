# Copyright (c) 2026, Team ERP and Contributors
# For license information, please see license.txt

"""TR Refund — padanan FoxPro Form/tr_recap.scx ("Temporary Receipt Refund").

Lembar penyelesaian uang muka per staff: mengumpulkan TR yang sudah PAID milik
satu staff, satu valas dan satu divisi, lalu menghadapkan total TR dengan total
PV yang memakainya. Selisihnya menentukan siapa membayar siapa.

	balance > 0  staff mengembalikan sisa uang
	balance < 0  perusahaan mengganti talangan staff

Tidak ada jurnal. FoxPro pun tidak pernah memposting dokumen ini: cmdupd.Click
badannya kosong dan tidak ada blok "POST RECAP" di post2gl*.prg. Satu-satunya
jejak di sana adalah trhdr_recap.printed, yang di sini jadi printed_date.

Angka per baris tidak dihitung ulang dari PV seperti colNtr.Valid di FoxPro.
Di sana perlu, karena trdtl.pv_cost baru tersinkron saat recap dibuka. Di
ERPNext payment_voucher.update_linked_documents() sudah menyegarkan total_tr,
total_pv dan balance milik Temporary Receipt setiap PV submit atau cancel, jadi
baris di sini cukup menyalin nilai yang sudah ada.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, today

from tbs_indoprostime.tbs_indoprostime.utils.accounting import validate_exchange_rate
from tbs_indoprostime.utils.audit_log import log_audit


class TRRefund(Document):
	def validate(self):
		validate_exchange_rate(self, "exchange_rate")
		self.validate_items()
		self.warn_reused_receipts()
		self.calculate_totals()

	def on_update(self):
		log_audit("TR Refund", self.name, "ADD" if self.flags.in_insert else "EDIT")

	def validate_items(self):
		"""Empat syarat FoxPro grdTr.colNtr.Valid:

			set filter to NOT empty(paid) AND staff = mstaff and valas+divisi = mkey

		Larangan TR kembar dalam satu dokumen tidak ada di FoxPro, tapi di sana
		dbf_update menghapus baris tanpa ntr; di ERPNext baris kembar membuat
		total ganda tanpa peringatan apa pun.
		"""
		seen = {}

		for row in self.items:
			receipt = frappe.db.get_value(
				"Temporary Receipt",
				row.temporary_receipt,
				[
					"company",
					"staff",
					"currency",
					"division",
					"paid_date",
					"status",
					"total_tr",
					"total_pv",
					"balance",
					"docstatus",
				],
				as_dict=True,
			)
			if not receipt:
				frappe.throw(
					_("Row {0}: Temporary Receipt {1} not found").format(
						row.idx, row.temporary_receipt
					)
				)

			if row.temporary_receipt in seen:
				frappe.throw(
					_("Row {0}: {1} already entered in row {2}").format(
						row.idx, row.temporary_receipt, seen[row.temporary_receipt]
					)
				)
			seen[row.temporary_receipt] = row.idx

			if receipt.docstatus != 1:
				frappe.throw(
					_("Row {0}: {1} is not submitted").format(row.idx, row.temporary_receipt)
				)
			if not receipt.paid_date:
				frappe.throw(
					_("Row {0}: {1} has not been paid").format(row.idx, row.temporary_receipt)
				)
			if receipt.company != self.company:
				frappe.throw(
					_("Row {0}: {1} belongs to company {2}").format(
						row.idx, row.temporary_receipt, receipt.company
					)
				)
			if receipt.staff != self.staff:
				frappe.throw(
					_("Row {0}: {1} belongs to staff {2}").format(
						row.idx, row.temporary_receipt, receipt.staff
					)
				)
			if receipt.currency != self.currency:
				frappe.throw(
					_("Row {0}: {1} is in {2}").format(
						row.idx, row.temporary_receipt, receipt.currency
					)
				)
			if self.division and receipt.division != self.division:
				frappe.throw(
					_("Row {0}: {1} belongs to division {2}").format(
						row.idx, row.temporary_receipt, receipt.division
					)
				)

			# Selalu dibaca ulang: nilainya milik Temporary Receipt, bukan diketik.
			row.total_tr = flt(receipt.total_tr)
			row.total_pv = flt(receipt.total_pv)
			row.balance = flt(receipt.balance)

	def warn_reused_receipts(self):
		"""TR yang sudah masuk TR Refund lain hanya diperingatkan, tidak ditolak.

		FoxPro tidak punya cegahan apa pun dan datanya memang mengandung 2.151
		TR yang muncul di lebih dari satu recap, jadi memblokirnya di sini akan
		menolak pola kerja yang sudah berjalan.
		"""
		names = [row.temporary_receipt for row in self.items if row.temporary_receipt]
		if not names:
			return

		rows = frappe.get_all(
			"TR Refund Item",
			filters={
				"temporary_receipt": ["in", names],
				"docstatus": 1,
				"parent": ["!=", self.name],
			},
			fields=["temporary_receipt", "parent"],
		)
		if rows:
			frappe.msgprint(
				_("Already in another TR Refund: {0}").format(
					", ".join(f"{row.temporary_receipt} ({row.parent})" for row in rows)
				),
				indicator="orange",
				alert=True,
			)

	def get_statement_rows(self):
		"""Baris cetakan gaya laporan berjalan, padanan Trm_recap.Frx.

		FoxPro membangun cursor temp: per TR satu baris kode 'R' senilai TR,
		lalu satu baris kode 'V' per Payment Voucher dengan nilai negatif dan
		nomor "<PV>/TR:<TR>". Dipanggil dari print_format/tr_refund.
		"""
		names = [row.temporary_receipt for row in self.items if row.temporary_receipt]
		vouchers = _get_vouchers_by_receipt(names)
		rows = []

		for item in self.items:
			rows.append(
				{
					"code": "R",
					"date": item.transaction_date,
					"number": item.temporary_receipt,
					"description": item.description or item.job_no,
					"amount": flt(item.total_tr),
				}
			)
			for voucher in vouchers.get(item.temporary_receipt, []):
				rows.append(
					{
						"code": "V",
						"date": voucher.transaction_date,
						"number": f"{voucher.name}/TR:{item.temporary_receipt}",
						"description": voucher.supplier,
						"amount": -flt(voucher.cost),
					}
				)

		return rows

	def calculate_totals(self):
		self.total_tr = sum(flt(row.total_tr) for row in self.items)
		self.total_pv = sum(flt(row.total_pv) for row in self.items)
		self.balance = flt(self.total_tr) - flt(self.total_pv)


def _get_vouchers_by_receipt(names):
	"""Nilai PV per TR: satu baris per Payment Voucher, hanya yang sudah submit."""
	if not names:
		return {}

	rows = frappe.db.sql(
		"""
		select
			pvi.temporary_receipt, pv.name, pv.transaction_date, pv.supplier,
			sum(pvi.cost) as cost
		from `tabPayment Voucher Item` pvi
		inner join `tabPayment Voucher` pv on pv.name = pvi.parent
		where pvi.temporary_receipt in %(names)s and pv.docstatus = 1
		group by pvi.temporary_receipt, pv.name, pv.transaction_date, pv.supplier
		order by pv.transaction_date, pv.name
		""",
		{"names": names},
		as_dict=True,
	)

	by_receipt = {}
	for row in rows:
		by_receipt.setdefault(row.temporary_receipt, []).append(row)
	return by_receipt


@frappe.whitelist()
def get_tr_candidates(company, staff, currency, division=None):
	"""TR yang memenuhi empat syarat FoxPro, untuk tombol Get Temporary Receipts."""
	frappe.has_permission("Temporary Receipt", "read", throw=True)

	filters = {
		"company": company,
		"staff": staff,
		"currency": currency,
		"docstatus": 1,
		"paid_date": ["is", "set"],
	}
	if division:
		filters["division"] = division

	return frappe.get_all(
		"Temporary Receipt",
		filters=filters,
		fields=[
			"name",
			"transaction_date",
			"sales_order",
			"job_no",
			"division",
			"total_tr",
			"total_pv",
			"balance",
		],
		order_by="transaction_date, name",
	)


@frappe.whitelist()
def mark_printed(name):
	"""Stempel tanggal cetak dan catat jejak per TR.

	FoxPro frecap_trprint.scx menulis fLogs_add('trlog.dbf', trhdr.ntr,
	'TR RECAP', ...) untuk setiap TR dalam recap, lalu mengisi
	trhdr_recap.printed. Keduanya ditiru di sini.
	"""
	doc = frappe.get_doc("TR Refund", name)
	doc.check_permission("print")

	if not doc.printed_date:
		doc.db_set("printed_date", today(), update_modified=False)

	log_audit("TR Refund", name, "PRINT")
	for row in doc.items:
		log_audit(
			"Temporary Receipt",
			row.temporary_receipt,
			"TR REFUND",
			link_doctype="TR Refund",
			link_name=name,
		)

	return doc.printed_date or today()
