# Copyright (c) 2026, milind and contributors
# For license information, please see license.txt

"""Quotation Item Master: one item that can be put on a quotation of a given Quotation Type, with its
standard rate.

Working: the fields are defined in quotation_item_master.json. The record gets a running number
(QIM-00001). It is not named by item code, because the old table holds the same Quotation Type +
Item Code + Sr No twice for two different items. The old records are loaded by
manav/manav/import_legacy.py.

Created: 2026-10-12, from the old table "Quotation Item Master".

CHANGE NOTE
Date: 2026-12-01
Change: validate() warns (does not stop) when another record has the same Quotation Type + Item
Code (warn_if_duplicate). Checked only for a new record or when one of the two changes, so editing
an old duplicate does not repeat the message. The form also warns while the code is typed
(quotation_item_master.js), and has a "Copy Sub-Items" button.
Reason: The user asked for a warning, not a block: a new item, a Duplicate or a Data Import row could
save the same code twice without any message, and the item then shows twice on quotations. A block
is not used because the old data already holds such pairs.
"""

import frappe
from frappe import _
from frappe.model.document import Document


class QuotationItemMaster(Document):
	"""One item that can be put on a quotation of a given Quotation Type."""

	def validate(self):
		self.warn_if_duplicate()

	def warn_if_duplicate(self):
		"""Orange message naming the records that already have this Quotation Type + Item Code. The
		record is still saved."""
		if not (self.quotation_type and self.item_code):
			return
		if not (self.is_new() or self.has_value_changed("item_code") or self.has_value_changed("quotation_type")):
			return
		# The database compares without case, so "ms-400" also finds "MS-400".
		others = frappe.get_all(
			"Quotation Item Master",
			filters={
				"quotation_type": self.quotation_type,
				"item_code": self.item_code.strip(),
				"name": ["!=", self.name or ""],
			},
			pluck="name",
			order_by="creation asc",
		)
		if others:
			frappe.msgprint(
				_("Item Code {0} is already in Quotation Type {1}: {2}. Saved anyway; it will show more than once when choosing items on a quotation.").format(
					frappe.bold(self.item_code), frappe.bold(self.quotation_type), ", ".join(others)
				),
				title=_("Duplicate Item Code"),
				indicator="orange",
			)
