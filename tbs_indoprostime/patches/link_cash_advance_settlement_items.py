import frappe

from tbs_indoprostime.tbs_indoprostime.doctype.cash_advance.cash_advance import (
	update_cash_advance_items,
)


def execute():
	"""Kaitkan baris settlement lama ke baris rencana Cash Advance, lalu isi Settled/Balance.

	Baris settlement yang dibuat sebelum ca_detail ada tidak menyimpan asal barisnya.
	Prefill dulu menyalin description apa adanya, jadi baris dicocokkan lewat description
	selama padanannya tepat satu. Yang tidak cocok dibiarkan kosong, seperti baris yang
	memang diketik sendiri.
	"""
	# Patch ini memakai kolom yang baru ditambahkan. sync_all() bisa melewati DocType
	# kalau modified di DB tidak lebih lama dari file, jadi muat ulang paksa dulu.
	frappe.reload_doctype("Cash Advance Item", force=True)
	frappe.reload_doctype("Cash Advance Settlement Item", force=True)
	# Bukan kolom baru, tapi ikut terlewat: fetch_from Cost Center dari Cash Advance
	frappe.reload_doctype("Cash Advance Settlement", force=True)

	link_old_rows()

	for advance in frappe.get_all("Cash Advance", fields=["name", "status"]):
		update_cash_advance_items(
			advance.name, zero_balance=advance.status in ("Completed", "Cancelled")
		)


def link_old_rows():
	rows = frappe.get_all(
		"Cash Advance Settlement Item",
		filters={"ca_detail": ("is", "not set")},
		fields=["name", "parent", "description"],
	)
	rows = [row for row in rows if row.description]
	if not rows:
		return

	advances = {
		row.name: row.cash_advance
		for row in frappe.get_all(
			"Cash Advance Settlement",
			filters={"name": ("in", list({row.parent for row in rows}))},
			fields=["name", "cash_advance"],
		)
	}

	plans = {}
	for row in rows:
		advance = advances.get(row.parent)
		if not advance:
			continue
		if advance not in plans:
			plans[advance] = frappe.get_all(
				"Cash Advance Item", filters={"parent": advance}, fields=["name", "description"]
			)
		matches = [item.name for item in plans[advance] if item.description == row.description]
		if len(matches) == 1:
			frappe.db.set_value("Cash Advance Settlement Item", row.name, "ca_detail", matches[0])
