// Manav's addition to ERPNext's Item list: a "Sub-Items Tree" button that opens the page Machine
// Sub-Items Tree (manav/manav/page/machine_sub_items): the machines with their sub-items as a tree.
//
// Working: loaded through `doctype_list_js` in hooks.py, after ERPNext's item_list.js, so it
// extends frappe.listview_settings["Item"]: ERPNext's own onload is still called first. Uses the
// documented list settings `onload` and listview.page.add_inner_button (Frappe 16.33.1).
//
// Created: 2026-10-19, at the user's request for a tree of the sub-items in the Items list.
//
// CHANGE NOTE
// Date: 2026-12-12
// Change: "Image to Item" button beside Sub-Items Tree: reads a picture of the specifications and
// opens a new Item filled with it (window.manav_image_to_item from image_to_item.js, which hooks.py
// loads before this file). Shown only to a user who may create Items.
// Reason: The user asked for the button on the Item list.

(() => {
	const settings = (frappe.listview_settings["Item"] = frappe.listview_settings["Item"] || {});
	const erpnext_onload = settings.onload;

	settings.onload = function (listview) {
		if (erpnext_onload) erpnext_onload.call(this, listview);
		listview.page.add_inner_button(__("Sub-Items Tree"), () => frappe.set_route("machine-sub-items"));
		if (frappe.model.can_create("Item") && window.manav_image_to_item) {
			listview.page.add_inner_button(__("Image to Item"), () => window.manav_image_to_item.new_item_from_image());
		}
	};
})();
