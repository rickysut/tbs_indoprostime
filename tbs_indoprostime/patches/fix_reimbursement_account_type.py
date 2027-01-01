"""Samakan account_type akun REIMBURSEMENT RECEIVABLE valas asing.

`110.30.060 - REIMBURSEMENT RECEIVALBE (IDR)` ber-`account_type` Current Asset,
tetapi saudaranya yang bervalas asing (070 USD, 080 EUR, 090 SGD, 100 GBP)
ber-Receivable. Akibatnya GL entry ke akun itu menuntut party
(`gl_entry.validate_party`), sementara Sales Invoice hanya mengisi party di
baris `debit_to` -- bukan di baris pendapatan. Customer Invoice tipe D bervalas
asing jadi tidak bisa di-submit sama sekali.

FoxPro memang membukukan baris reimbursement ke akun ini (`LINEITEM.GLREV`),
jadi yang perlu disamakan tipenya, bukan akunnya.

Akun ini akan hilang dari laporan bawaan Accounts Receivable dan AR Aging, yang
menyaring `account_type = 'Receivable'`. Itu justru menyamakan perlakuannya
dengan yang Rupiah, yang selama ini memang sudah di luar laporan itu.
"""

import frappe


def execute():
	accounts = frappe.get_all(
		"Account",
		filters={"account_type": "Receivable", "name": ("like", "%REIMBURSEMENT RECEIV%")},
		pluck="name",
	)
	for name in accounts:
		# db.set_value: hanya menyetel atribut akun, tanpa memicu validasi Account
		# yang menyentuh valas dan saldo.
		frappe.db.set_value("Account", name, "account_type", "Current Asset")
		print(f"  {name}: account_type -> Current Asset")
