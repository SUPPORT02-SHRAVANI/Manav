// Copyright (c) 2026, milind and contributors
// For license information, please see license.txt

// Form script of Quotation Sub Item Master: dropdowns on Main Item Code, Sub Item Code, Sub Item Type
// and UOM.
//
// Working: the four fields stay plain text (Data) in the doctype and get a suggestion list here,
// made with Frappe's Awesomplete as on the Item form (public/js/item.js). The list opens on a click
// and narrows as the user types; a value that is not in the list can still be typed. They are not
// Link fields because some old rows have a machine code that is not an Item (a Link would refuse to
// save them), and not Autocomplete fields because the list view would then lose its "contains"
// search on the codes.
//
// Everything is read with the user's own permissions (frappe.db.get_list).
//
// Created: 2026-12-31, at the user's request for dropdowns on this form.

frappe.ui.form.on("Quotation Sub Item Master", {
	refresh(frm) {
		add_dropdown(frm, "main_item_code", search_items);
		add_dropdown(frm, "sub_item_code", search_items);
		add_dropdown(frm, "sub_item_type", search_types);
		add_dropdown(frm, "uom", search_uoms);
	},

	// Main Item Name follows the code at once; on opening and saving the server gives it
	// (main_item_name in quotation_sub_item_master.py). Empty when the code is not an Item.
	main_item_code(frm) {
		const code = frm.doc.main_item_code;
		if (!code) return frm.set_value("main_item_name", "");
		return frappe.db.get_value("Item", code, "item_name").then((r) => {
			if (frm.doc.main_item_code !== code) return; // another code was picked meanwhile
			return frm.set_value("main_item_name", (r.message || {}).item_name || "");
		});
	},
});

// Items (not disabled) whose code or name contains the text
function search_items(text) {
	return frappe.db
		.get_list("Item", {
			fields: ["name", "item_name"],
			filters: { disabled: 0 },
			or_filters: [
				["name", "like", `%${text}%`],
				["item_name", "like", `%${text}%`],
			],
			order_by: "name asc",
			limit: 20,
		})
		.then((items) => (items || []).map((item) => ({ value: item.name, description: item.item_name })));
}

// The types already used on sub-items, so the same type is not typed in several spellings
function search_types(text) {
	return frappe.db
		.get_list("Quotation Sub Item Master", {
			fields: ["sub_item_type"],
			filters: { sub_item_type: ["like", `%${text}%`] },
			group_by: "sub_item_type",
			order_by: "sub_item_type asc",
			limit: 100,
		})
		.then((rows) =>
			(rows || [])
				.map((row) => ({ value: (row.sub_item_type || "").trim() }))
				// "0" is an empty type in a few old records
				.filter((type) => type.value && type.value !== "0")
		);
}

function search_uoms(text) {
	return frappe.db
		.get_list("UOM", {
			fields: ["name"],
			filters: { enabled: 1, name: ["like", `%${text}%`] },
			order_by: "name asc",
			limit: 50,
		})
		.then((uoms) => (uoms || []).map((uom) => ({ value: uom.name })));
}

// Put a dropdown on a text field. search(text) gives a promise of [{value, description}].
function add_dropdown(frm, fieldname, search) {
	const field = frm.fields_dict[fieldname];
	// no input while the form is read-only; the form keeps its inputs, so add the list only once
	if (!field || !field.$input || field.$input.data("manav-dropdown")) return;
	field.$input.data("manav-dropdown", 1).attr("autocomplete", "off");

	const esc = frappe.utils.escape_html;
	const awesomplete = new Awesomplete(field.$input.get(0), {
		minChars: 0,
		maxItems: 100,
		// nothing is picked by itself, so Enter keeps a typed value that is not in the list
		autoFirst: false,
		sort: false,
		filter: () => true, // the server already filtered
		item: (suggestion) => {
			// the description travels in the label, as Awesomplete keeps only label and value
			const description = suggestion.label !== suggestion.value ? suggestion.label : "";
			return $(`<li><a><strong>${esc(suggestion.value)}</strong>${
				description ? `<br><span class="small text-muted">${esc(description)}</span>` : ""
			}</a></li>`).get(0);
		},
		replace(suggestion) {
			this.input.value = suggestion.value;
		},
	});

	let latest = 0;
	const show = (text) => {
		const request = ++latest;
		search(text).then((rows) => {
			// skip an answer that arrives after a newer search, or after the user left the field
			if (request !== latest || !field.$input.is(":focus")) return;
			awesomplete.list = rows.map((row) => ({ label: row.description || row.value, value: row.value }));
			awesomplete.evaluate();
		});
	};
	// a click shows the whole list, also when the field already has a value to be changed
	field.$input.on("focus", () => show(""));
	field.$input.on(
		"input",
		frappe.utils.debounce(() => show((field.$input.val() || "").trim()), 300)
	);
	// a picked value goes into the document the same way as a typed one
	field.$input.on("awesomplete-selectcomplete", () => {
		latest++; // a search still under way must not open the list again
		field.$input.trigger("change");
	});
}
