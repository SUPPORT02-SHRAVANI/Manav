# Copyright (c) 2026, milind and contributors
# For license information, please see license.txt
# File: lead_dropdowns.py
# Purpose: The Lead Management dropdowns as masters: Lead Status, Location, Sector, Type of Company,
#          Business Size, Visit Type and Reason of Visit. Their order, colour, icon, default value,
#          closed / qualified meaning and branch are fields of the masters, so nothing is fixed in code.
# Created: 2026-12-31
# Reason: The user asked that every small dropdown of Lead Management (leads, visits) is a master.

import json  # 2026-12-31: reads the starting values file
from pathlib import Path  # 2026-12-31: finds that file beside this one

import frappe  # 2026-12-31: Frappe framework

DATA_FILE = Path(__file__).with_name("lead_dropdown_data.json")  # 2026-12-31: the starting values
STATUS = "Manav Lead Status"  # 2026-12-31: doctype name of the lead status master
LOCATION = "Manav Lead Location"  # 2026-12-31: doctype name of the location master
# 2026-12-31: settings a master may have besides its name and sequence (each master has only some)
SETTINGS = ("list_color", "icon", "is_default", "is_closed", "is_qualified", "branch")
SEQUENCE_STEP = 10  # 2026-12-31: gap between sequences, so a value can be put in between


# 2026-12-31: the content of the starting values file (masters, where they are used, colours).
def load_data():
	return json.loads(DATA_FILE.read_text(encoding="utf-8"))  # 2026-12-31: utf-8 because of the icons


# 2026-12-31: all values of one master in its order, each with its settings and colour code.
def get_rows(doctype):
	data = load_data()  # 2026-12-31: colour codes, and the values to use before the first migrate
	if frappe.db.table_exists(doctype):  # 2026-12-31: normal case, the master is on the site
		meta = frappe.get_meta(doctype)  # 2026-12-31: tells which settings this master has
		fields = ["name", *(f for f in SETTINGS if meta.has_field(f))]  # 2026-12-31: only existing columns
		rows = frappe.get_all(doctype, fields=fields, order_by="sequence asc, name asc")  # 2026-12-31: all values
	else:  # 2026-12-31: new code, site not migrated yet: the pages keep working with the starting values
		rows = [frappe._dict(row) for row in data["dropdowns"][doctype]["rows"]]  # 2026-12-31: same shape
	for row in rows:  # 2026-12-31: add the colour code of the chosen colour name
		row.hex = data["colours"].get(row.get("list_color")) or data["colours"]["gray"]  # 2026-12-31: gray if none
	return rows  # 2026-12-31: list of dicts


# 2026-12-31: names of the values that have a tick, e.g. every status with Closed ticked.
def names_with(doctype, flag):
	return [row.name for row in get_rows(doctype) if row.get(flag)]  # 2026-12-31: in the master's order


# 2026-12-31: before a lead / visit is validated: empty mandatory dropdowns get the master's default.
def fill_defaults(doc):
	for doctype, spec in load_data()["dropdowns"].items():  # 2026-12-31: every dropdown master
		for parent, fieldname in spec["used_in"]:  # 2026-12-31: every field that uses it
			field = doc.meta.get_field(fieldname) if parent == doc.doctype else None  # 2026-12-31: this document's field
			if not field or not field.reqd or doc.get(fieldname):  # 2026-12-31: optional or filled: leave it
				continue  # 2026-12-31: next field
			default = names_with(doctype, "is_default")  # 2026-12-31: the value(s) with Default ticked
			if default:  # 2026-12-31: none ticked: the user has to choose
				doc.set(fieldname, default[0])  # 2026-12-31: the first one by sequence


# 2026-12-31: everything the forms and lists need (public/js/manav_lead_dropdowns.js).
@frappe.whitelist()
def get_dropdown_info():
	dropdowns = load_data()["dropdowns"]  # 2026-12-31: the masters and where they are used
	return {  # 2026-12-31: doctype -> its fields and values
		doctype: {"used_in": spec["used_in"], "rows": get_rows(doctype)}  # 2026-12-31: one master
		for doctype, spec in dropdowns.items()  # 2026-12-31: all masters
	}


# 2026-12-31: search of every dropdown master (manav_lead_dropdowns.js, setup_form): all values by
# Sequence, not the most used first, the same way as the Stage dropdown (lead_board.stage_query).
@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def dropdown_query(doctype, txt, searchfield, start, page_len, filters):
	if doctype not in load_data()["dropdowns"]:  # 2026-12-31: only these masters may be read through it
		frappe.throw(frappe._("Not a Lead Management dropdown: {0}").format(doctype), frappe.PermissionError)  # 2026-12-31
	return frappe.get_all(  # 2026-12-31: the matching values
		doctype,  # 2026-12-31: the master being searched
		filters={"name": ["like", f"%{txt or ''}%"]},  # 2026-12-31: contains the typed text
		fields=["name"],  # 2026-12-31: the name is what is shown
		order_by="sequence asc, name asc",  # 2026-12-31: the order set in the master
		limit_page_length=0,  # 2026-12-31: all values; the usual 10 would hide the last ones
		as_list=True,  # 2026-12-31: the format Frappe's link search expects
	)


# 2026-12-31: after every migrate (lead_setup.setup_lead_masters): fill masters that are still empty. A
# filled master is left alone, so a value the user deleted or renamed does not come back.
def setup_dropdown_masters():
	for doctype, spec in load_data()["dropdowns"].items():  # 2026-12-31: every dropdown master
		if not frappe.db.exists("DocType", doctype):  # 2026-12-31: not migrated yet
			continue  # 2026-12-31: next master
		values = take_over_custom_options(doctype, spec)  # 2026-12-31: options added in Customize Form
		if not frappe.db.count(doctype):  # 2026-12-31: first time only
			for row in spec["rows"]:  # 2026-12-31: the old fixed options
				add_value(doctype, spec, row)  # 2026-12-31: with their colour, default etc.
			values += values_in_use(spec)  # 2026-12-31: values on old records that were no option any more
		for value in values:  # 2026-12-31: every extra value found
			add_value(doctype, spec, {"name": value})  # 2026-12-31: added at the end when missing


# 2026-12-31: add one value to a master, after the values it already has.
def add_value(doctype, spec, row):
	if frappe.db.exists(doctype, row["name"]):  # 2026-12-31: already there
		return  # 2026-12-31: never overwrite the user's settings
	values = {key: value for key, value in row.items() if key != "name"}  # 2026-12-31: its settings
	if values.get("branch") and not frappe.db.exists("Branch", values["branch"]):  # 2026-12-31: branch not on this site
		values.pop("branch")  # 2026-12-31: left empty, can be chosen in the master
	last = frappe.get_all(doctype, order_by="sequence desc", pluck="sequence", limit=1)  # 2026-12-31: highest sequence
	values["sequence"] = (last[0] or 0) + SEQUENCE_STEP if last else SEQUENCE_STEP  # 2026-12-31: next one
	values[spec["name_field"]] = row["name"]  # 2026-12-31: the field that names the record
	frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True)  # 2026-12-31: save it


# 2026-12-31: the different values saved on leads / visits in the fields of one master.
def values_in_use(spec):
	found = []  # 2026-12-31: collected values
	for parent, fieldname in spec["used_in"]:  # 2026-12-31: every field that uses the master
		if not frappe.db.has_column(parent, fieldname):  # 2026-12-31: custom field not made yet (new site)
			continue  # 2026-12-31: next field
		found += frappe.get_all(  # 2026-12-31: each value once
			parent,  # 2026-12-31: Manav Lead or Manav Visit
			filters={fieldname: ["is", "set"]},  # 2026-12-31: not the empty ones
			pluck=fieldname,  # 2026-12-31: only the value
			distinct=True,  # 2026-12-31: no repeats
			order_by=fieldname,  # 2026-12-31: distinct needs its own column as the order
		)
	return found  # 2026-12-31: list of texts


# 2026-12-31: options changed in Customize Form are Property Setters; they would override the new link to
# the master. Their values are returned (to be added to the master) and the Property Setters removed.
def take_over_custom_options(doctype, spec):
	found = []  # 2026-12-31: collected values
	for parent, fieldname in spec["used_in"]:  # 2026-12-31: every field that uses the master
		for setter in frappe.get_all(  # 2026-12-31: its customized options / type
			"Property Setter",  # 2026-12-31: where Customize Form saves changes
			filters={"doc_type": parent, "field_name": fieldname, "property": ["in", ["options", "fieldtype"]]},  # 2026-12-31
			fields=["name", "property", "value"],  # 2026-12-31: what was changed
		):
			if setter.value in (doctype, "Link"):  # 2026-12-31: already fits the master
				continue  # 2026-12-31: keep it
			if setter.property == "options":  # 2026-12-31: one option per line
				found += [line.strip() for line in (setter.value or "").split("\n") if line.strip()]  # 2026-12-31
			frappe.delete_doc("Property Setter", setter.name, ignore_permissions=True, force=True)  # 2026-12-31: old list
			frappe.clear_cache(doctype=parent)  # 2026-12-31: the form shows the change at once
	return found  # 2026-12-31: list of texts
