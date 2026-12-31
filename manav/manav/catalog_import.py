# Copyright (c) 2026, milind and contributors
# For license information, please see license.txt

"""Load the Manav EDM catalog machines for Jagdeep (Quotation Type 7) into Item and Quotation
Item Master.

Working: the 15 machines of "Manav EDM series catalog.pdf" (MS, MK and DE series) are typed out in
catalog_data/jagdeep_edm_catalog.json, laid out like the catalog's tables: per series the models,
and per specification row one value for all models or one value per model. For each model
import_jagdeep_edm_catalog() creates:
- an Item: code from the model name ("MS 400" -> "MS-400"), Item Group of the Quotation Type, unit
  Nos, the Quotation Type, and the description as a title and bulleted points ("label : value"),
  which the quotation prints as its "*" points;
- a Quotation Item Master record of that Quotation Type: the next Sr No, qty 1, rate 0 (the
  catalog has no prices), HSN 84563000, and the points as its Standard Specifications.
An item code (or Quotation Type + item code) that is already there is skipped, or brought up to
date with update_existing=1. Nothing is deleted.

    bench --site manav.local execute manav.manav.catalog_import.import_jagdeep_edm_catalog

Created: 2026-11-14, at the user's request: the Jagdeep EDM catalog in Item and Quotation Item
Master.

CHANGE NOTE
Date: 2026-11-14
Change: Removed the "Import from Catalog PDF" button and the reading of uploaded PDFs (first by
Claude, then by OCR); only the load of the typed-out catalog is left.
Reason: The user asked to delete the catalog-reading program.
"""

import html
import json
import os
import re

import frappe
from frappe import _

DEFAULT_UOM = "Nos"
QIM_UOM = "NOS"  # the old Quotation Item Master rows write the unit in capitals

BUNDLED_CATALOG = os.path.join(os.path.dirname(__file__), "catalog_data", "jagdeep_edm_catalog.json")

# HSN code of electro-discharge machine tools (wirecut and drill EDM): 8456 30 00.
EDM_HSN = "84563000"


def import_jagdeep_edm_catalog(quotation_type="7", update_existing=0):
	"""Load the typed-out Manav EDM catalog (MS, MK, DE series; 15 machines) for Jagdeep (type 7).

	bench --site manav.local execute manav.manav.catalog_import.import_jagdeep_edm_catalog
	Safe to run again: codes already there are skipped (pass update_existing=1 to refresh them).
	"""
	with open(BUNDLED_CATALOG, encoding="utf-8") as f:
		data = json.load(f)
	report = import_data(data, quotation_type, frappe.utils.cint(update_existing), EDM_HSN)
	for key, values in report.items():
		print(f"{key}: {len(values)}")
		for value in values:
			print(f"  {value}")
	return report


def item_code_of(model):
	"""Item code of a model name: "MS 400" -> "MS-400", "MK 7740F" -> "MK-7740F"."""
	return re.sub(r"[\s/]+", "-", (model or "").strip()).upper()


def models_of(data):
	"""One dict per model: code, name, points (features, then "label : value")."""
	for series in data["series"]:
		for index, model in enumerate(series["models"]):
			specs = []
			for row in series["specifications"]:
				values = row["values"]
				value = values[0] if len(values) == 1 else values[index]
				if value:
					specs.append(f"{row['label']} : {value}")
			name = f"{series['machine_type']} - {model}".upper() if series.get("machine_type") else model.upper()
			yield {
				"item_code": item_code_of(model),
				# Item Name holds up to 140 characters
				"item_name": name[:140],
				"features": series.get("features") or [],
				"specifications": specs,
			}


def import_data(data, quotation_type, update_existing=False, hsn_code=None):
	if not frappe.db.exists("Quotation Type", quotation_type):
		frappe.throw(_("Quotation Type {0} not found.").format(quotation_type))
	item_group = frappe.db.get_value("Quotation Type", quotation_type, "item_group") or ensure_item_group(quotation_type)
	if not frappe.db.exists("UOM", DEFAULT_UOM):
		frappe.get_doc({"doctype": "UOM", "uom_name": DEFAULT_UOM}).insert(ignore_permissions=True)

	next_sr_no = (
		frappe.db.sql("select max(sr_no) from `tabQuotation Item Master` where quotation_type = %s", quotation_type)[0][0] or 0
	) + 1

	report = {"created_items": [], "updated_items": [], "skipped_items": [], "created_qim": [], "updated_qim": [], "skipped_qim": [], "failed": []}
	for model in models_of(data):
		code = model["item_code"]
		try:
			frappe.db.savepoint("catalog_row")
			save_item(model, quotation_type, item_group, update_existing, report)
			if save_qim(model, quotation_type, next_sr_no, update_existing, hsn_code, report):
				next_sr_no += 1
		except Exception as e:
			frappe.db.rollback(save_point="catalog_row")
			frappe.log_error(title=f"Jagdeep EDM catalog import: {code}", message=frappe.get_traceback())
			report["failed"].append(f"{code}: {e}")
	frappe.db.commit()
	return report


def ensure_item_group(quotation_type):
	"""Item Group for a Quotation Type that has none set: its description (e.g. "Jagdeep")."""
	from frappe.utils.nestedset import get_root_of

	name = (frappe.db.get_value("Quotation Type", quotation_type, "description") or "Machines").title()
	if not frappe.db.exists("Item Group", name):
		frappe.get_doc({"doctype": "Item Group", "item_group_name": name, "parent_item_group": get_root_of("Item Group")}).insert(
			ignore_permissions=True
		)
	return name


def description_html(model):
	"""Title and bulleted points, the form the quotation prints as "*" points (macro describe)."""
	points = model["features"] + model["specifications"]
	items = "".join(f"<li>{html.escape(point, quote=False)}</li>" for point in points)
	return f"<p>{html.escape(model['item_name'], quote=False)}</p><ul>{items}</ul>"


def save_item(model, quotation_type, item_group, update_existing, report):
	code = model["item_code"]
	existing = frappe.db.get_value("Item", code, "name")  # the database compares codes without case
	if existing:
		if not update_existing:
			report["skipped_items"].append(existing)
			return
		doc = frappe.get_doc("Item", existing)
		doc.item_name = model["item_name"]
		doc.description = description_html(model)
		if not doc.get("custom_quotation_type"):
			doc.custom_quotation_type = quotation_type
		doc.save(ignore_permissions=True)
		report["updated_items"].append(existing)
		return
	frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": code,
			"item_name": model["item_name"],
			"item_group": item_group,
			"stock_uom": DEFAULT_UOM,
			"is_stock_item": 1,
			"custom_quotation_type": quotation_type,
			"description": description_html(model),
		}
	).insert(ignore_permissions=True)
	report["created_items"].append(code)


def save_qim(model, quotation_type, sr_no, update_existing, hsn_code, report):
	"""Create or update the Quotation Item Master record; True when a new Sr No was used."""
	code = model["item_code"]
	specifications = [{"specification": point} for point in model["specifications"]]
	existing = frappe.db.get_value("Quotation Item Master", {"quotation_type": quotation_type, "item_code": code}, "name")
	if existing:
		if not update_existing:
			report["skipped_qim"].append(existing)
			return False
		doc = frappe.get_doc("Quotation Item Master", existing)
		doc.item_description = model["item_name"]
		if hsn_code:
			doc.hsn_code = hsn_code
		doc.set("specifications", specifications)
		doc.save(ignore_permissions=True)
		report["updated_qim"].append(existing)
		return False
	doc = frappe.get_doc(
		{
			"doctype": "Quotation Item Master",
			"quotation_type": quotation_type,
			"item_code": code,
			"sr_no": sr_no,
			"uom": QIM_UOM,
			"hsn_code": hsn_code,
			"qty": 1,
			"rate": 0,
			"amount": 0,
			"item_description": model["item_name"],
			"specifications": specifications,
		}
	).insert(ignore_permissions=True)
	report["created_qim"].append(f"{doc.name} ({code})")
	return True
