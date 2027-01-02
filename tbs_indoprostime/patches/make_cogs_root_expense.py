"""Jadikan grup COGS (420.00.000) akun root ber-`root_type` Expense.

Di FoxPro `TYPE` adalah atribut tiap akun dan tidak diwarisi dari induknya,
jadi `400.00.000 REVENUE & COGS` boleh bertipe REVENUE sementara anaknya
`420.00.000 COGS` bertipe EXPENSE (`GLDBF/ACCOUNT.DBF`). ERPNext tidak
mengizinkan satu pohon punya dua `root_type`: `Account.set_root_and_report_type`
selalu menimpa `root_type` anak dari induknya. Waktu migrasi, seluruh cabang 400
karena itu ikut jadi Income -- termasuk 420.00.010 COGS (IDR) yang dipakai
`get_default_expense_account`.

Satu-satunya cara membuat 420 jadi Expense adalah mengeluarkannya dari bawah
400. Patch ini menjadikannya root tersendiri, sejajar dengan 500.00.000 dan
700.00.000 (700 di FoxPro juga LEVEL 2, dan di ERPNext sudah berdiri sebagai
root). `parent_account` ber-`reqd: 1`, jadi penyimpanan memakai
`ignore_mandatory`; keenam akun anaknya ikut berubah lewat cascade
`set_root_and_report_type`.

Laba bersih tidak berubah: selama ini debit di akun COGS mengurangi sisi Income,
jadi Revenue - COGS tetap sama. Yang berubah adalah penyajian Profit and Loss
(Total Income tidak lagi dipotong COGS) dan akun 420.xx kini lolos filter
`root_type: "Expense"` di field default Company.
"""

import frappe

ACCOUNT_NUMBER = "420.00.000"


def execute():
	groups = frappe.get_all(
		"Account",
		filters={"account_number": ACCOUNT_NUMBER, "is_group": 1},
		fields=["name", "parent_account", "root_type"],
	)
	if not groups:
		print(f"  akun grup {ACCOUNT_NUMBER} tidak ada, dilewati")
		return

	for group in groups:
		if not group.parent_account and group.root_type == "Expense":
			print(f"  {group.name}: sudah root Expense, dilewati")
			continue

		doc = frappe.get_doc("Account", group.name)
		doc.parent_account = None
		doc.root_type = "Expense"
		doc.report_type = "Profit and Loss"
		doc.flags.ignore_mandatory = True
		doc.save()

		children = frappe.get_all(
			"Account",
			filters={"lft": (">", doc.lft), "rgt": ("<", doc.rgt)},
			fields=["name", "root_type"],
			order_by="lft",
		)
		salah = [c.name for c in children if c.root_type != "Expense"]
		if salah:
			frappe.throw(
				f"root_type anak {doc.name} tidak ikut berubah: {', '.join(salah)}"
			)

		print(f"  {doc.name}: root_type -> Expense, lepas dari {group.parent_account}")
		print(f"  {len(children)} akun anak ikut jadi Expense")
