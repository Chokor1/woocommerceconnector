# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt

from __future__ import unicode_literals
import frappe

def create_weight_uom():
	for unit in ['g', 'kg', 'lbs', 'oz']:
		if not frappe.db.get_value("UOM", unit.title(), "name"):
			uom = frappe.new_doc("UOM")
			uom.uom_name = unit.title()
			uom.insert(ignore_permissions=True)


DASHBOARD_ROLE = "WooCommerce Manager"

def ensure_role():
	"""Role that opens the dashboard (/woocommerce) without being System Manager."""
	if not frappe.db.exists("Role", DASHBOARD_ROLE):
		frappe.get_doc({"doctype": "Role", "role_name": DASHBOARD_ROLE, "desk_access": 1}).insert(ignore_permissions=True)
		frappe.db.commit()
