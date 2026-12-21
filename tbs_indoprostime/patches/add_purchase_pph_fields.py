"""Field PPh 23 di Purchase Invoice.

Padanan `VINVOICE.AMOUNT_PPH`. Di FoxPro angkanya turunan: `vinvoice.scx`
menjumlahkan `vline.cost` dari baris yang deskripsinya mengandung 'PPH 23' atau
'PPH23'. Tidak ada tarif dan tidak ada akun PPh di sisi AP — `post2gl.prg`
memposting tiap baris ke `vline.glcogs` lalu kredit `GLAP`, jadi PPh vendor
tercatat sebagai biaya (COLLECTION COST), bukan pajak yang dipotong.

Pencocokan teks itu tidak ditiru karena datanya kotor (ada 'PPHN23', '(IPPH 23)',
dan satu baris FREIGHT CHARGE yang ikut terhitung karena deskripsinya terpotong).
Penggantinya checkbox per baris, sejajar dengan `Item.custom_pph` di sisi AR.

Lihat `foxpro/ar-ap-statement.md` §6.
"""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	create_custom_fields(
		{
			"Purchase Invoice": [
				{
					"fieldname": "custom_pph_amount",
					"label": "PPh 23 Amount",
					"fieldtype": "Currency",
					"options": "currency",
					"insert_after": "custom_division",
					"read_only": 1,
					"no_copy": 1,
					"description": "Jumlah baris yang ditandai PPh 23.",
				}
			],
			"Purchase Invoice Item": [
				{
					"fieldname": "custom_pph",
					"label": "PPh 23",
					"fieldtype": "Check",
					"insert_after": "amount",
					"description": "Tandai kalau baris ini adalah PPh 23, bukan biaya biasa.",
				}
			],
		}
	)
