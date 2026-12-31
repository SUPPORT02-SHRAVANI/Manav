// Copyright (c) 2026, milind and contributors
// For license information, please see license.txt

// Quotation Item Master form: an orange note at the top while the Quotation Type + Item Code typed
// in are already used by another record, before the user saves.
//
// Working: on load and whenever Quotation Type or Item Code changes, the other records with the
// same pair are read (frappe.db.get_list, the user's own permissions; the database compares codes
// without case) and named in the note. Only a warning: saving is still allowed, and the server
// shows the same warning on save (quotation_item_master.py, warn_if_duplicate). The
// "Copy Sub-Items" button of this form is in public/js/copy_sub_items.js.
//
// Created: 2026-12-01, the user asked for a warning when an item that already exists is made again.
//
// CHANGE NOTE
// Date: 2026-12-12
// Change: The form also has an "Image to Item" button; it is in public/js/image_to_item.js
// (shared with the Item form, loaded through doctype_js in hooks.py), not in this file.
// Reason: The user asked for the button on both Quotation Item Master and Item.

frappe.ui.form.on("Quotation Item Master", {
	refresh: manav_qim_check_duplicate,
	quotation_type: manav_qim_check_duplicate,
	item_code: manav_qim_check_duplicate,
});

function manav_qim_check_duplicate(frm) {
	const type = frm.doc.quotation_type;
	const code = (frm.doc.item_code || "").trim();
	if (!type || !code) return frm.set_intro("");
	frappe.db
		.get_list("Quotation Item Master", {
			filters: { quotation_type: type, item_code: code, name: ["!=", frm.doc.name] },
			fields: ["name", "sr_no", "item_description"],
			order_by: "creation asc",
			limit: 5,
		})
		.then((rows) => {
			// the user may have typed on meanwhile; show only the answer for what is in the form now
			if (frm.doc.quotation_type !== type || (frm.doc.item_code || "").trim() !== code) return;
			if (!rows.length) return frm.set_intro("");
			const esc = frappe.utils.escape_html;
			const list = rows
				.map((r) => `<a href="/app/quotation-item-master/${encodeURIComponent(r.name)}">${esc(r.name)}</a>${r.item_description ? " (" + esc(r.item_description.slice(0, 60)) + ")" : ""}`)
				.join(", ");
			frm.set_intro(__("Item Code {0} is already in Quotation Type {1}: {2}. You can still save.", [esc(code), esc(type), list]), "orange");
		});
}

