# Copyright (c) 2026, milind and contributors
# For license information, please see license.txt

"""Quotation Sub Item Master: one option or accessory (sub item) that can be quoted with a main item,
e.g. 32GB memory for machine CL-1.

Working: the fields are defined in quotation_sub_item_master.json. The record gets a running number
(QSI-00001). Main Item Code is plain text and not a link, because one item code has several
Quotation Item Master records. Main Item Name is looked up from the Item each time a record is
opened. The old records are loaded by manav/manav/import_legacy.py.

Created: 2026-10-12, from the old table "Quotation Sub Item Master".

CHANGE NOTE
Date: 2026-11-03
Change: Added "Active" (active, ticked by default): an inactive sub-item is no longer offered on new
quotations (quotation.get_options, quotation_head.get_options); the Item form's Sub-Items table
adds sub-items and switches them on and off (item_tree.py).
Reason: The user asked for sub-items in table form on the Item, with adding and activate /
deactivate.

CHANGE NOTE
Date: 2026-12-31
Change: Added "Main Item Name" (main_item_name), a virtual field: nothing is stored, so the old
records show it without a data patch and a renamed Item shows its new name.
Reason: The user asked for the main item's name on the form.
"""

import frappe
from frappe.model.document import Document


class QuotationSubItemMaster(Document):
	"""One option or accessory."""

	@property
	def main_item_name(self):
		"""The Item Name of the main item; empty when the code is not an Item (a few old records)."""
		if not self.main_item_code:
			return None
		return frappe.db.get_value("Item", self.main_item_code, "item_name", cache=True)
