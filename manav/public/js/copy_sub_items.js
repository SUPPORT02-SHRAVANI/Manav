// Copyright (c) 2026, milind and contributors
// For license information, please see license.txt

// "Copy Sub-Items" button on the Item form and on the Quotation Item Master form (loaded through
// `doctype_js` in hooks.py for both).
//
// Working: sub-items (options, accessories) are separate Quotation Sub Item Master records joined to
// their machine by Main Item Code, so Frappe's Duplicate does not bring them along. The button asks
// for the item to copy from, shows how many sub-items it has, and calls
// manav.manav.item_tree.copy_sub_items, which makes its active sub-items again for this form's item
// code and skips the ones this code already has. The form is then reloaded, so the Item's Sub-Items
// table shows the new rows.
// The item code of the form: Item -> its name; Quotation Item Master -> its Item Code field.
// The button is shown only on a saved record, to a user who may create Quotation Sub Item Master.
//
// Created: 2026-12-01, the user asked for a Copy Sub-Items button on both forms.

(function () {
	// hooks.py loads this file once per form; set the handlers up only once
	if (window.manav_copy_sub_items_loaded) return;
	window.manav_copy_sub_items_loaded = true;

	const FORMS = {
		Item: (frm) => frm.doc.name,
		"Quotation Item Master": (frm) => (frm.doc.item_code || "").trim(),
	};

	Object.keys(FORMS).forEach((doctype) => {
		frappe.ui.form.on(doctype, {
			refresh(frm) {
				const code = FORMS[doctype](frm);
				if (frm.is_new() || !code || !frappe.model.can_create("Quotation Sub Item Master")) return;
				frm.add_custom_button(__("Copy Sub-Items"), () => copy_dialog(frm, code));
			},
		});
	});

	function copy_dialog(frm, to_code) {
		const esc = frappe.utils.escape_html;
		const dialog = new frappe.ui.Dialog({
			title: __("Copy Sub-Items to {0}", [esc(to_code)]),
			fields: [
				{
					fieldname: "from_item_code",
					fieldtype: "Link",
					options: "Item",
					label: __("Copy from item"),
					reqd: 1,
					description: __("Its active sub-items are added to {0}. Sub-items {0} already has are skipped.", [esc(to_code)]),
					onchange() {
						const from = dialog.get_value("from_item_code");
						if (!from) return;
						// how many the chosen item has, before the user presses Copy
						frappe
							.call({ method: "manav.manav.item_tree.count_sub_items", args: { item_code: from } })
							.then((r) => {
								if (dialog.get_value("from_item_code") !== from) return;
								dialog.set_df_property(
									"from_item_code",
									"description",
									__("{0} has {1} sub-items (inactive ones are not copied).", [esc(from), r.message || 0])
								);
							});
					},
				},
			],
			primary_action_label: __("Copy"),
			primary_action(values) {
				frappe
					.call({
						method: "manav.manav.item_tree.copy_sub_items",
						args: { from_item_code: values.from_item_code, to_item_code: to_code },
						freeze: true,
					})
					.then((r) => {
						const res = r.message || { created: [], skipped: [] };
						dialog.hide();
						const lines = [__("{0} sub-items copied to {1}.", [res.created.length, esc(to_code)])];
						if (res.skipped.length) {
							lines.push(__("Already there, skipped: {0}", [res.skipped.map(esc).join(", ")]));
						}
						frappe.msgprint({ title: __("Copy Sub-Items"), message: lines.join("<br>"), indicator: "green" });
						frm.reload_doc();
					});
			},
		});
		dialog.show();
	}
})();
