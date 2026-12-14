# -*- coding: utf-8 -*-
# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from __future__ import unicode_literals
import frappe
import json
from frappe.utils import cstr, cint, add_days, nowdate
from .exceptions import woocommerceSetupError

def disable_woocommerce_sync_for_item(item, rollback=False):
	"""Disable Item if not exist on woocommerce"""
	if rollback:
		frappe.db.rollback()
		
	item.sync_with_woocommerce = 0
	item.sync_qty_with_woocommerce = 0
	item.save(ignore_permissions=True)
	frappe.db.commit()

def disable_woocommerce_sync_on_exception():
	frappe.db.rollback()
	frappe.db.set_value("WooCommerce Config", None, "enable_woocommerce", 0)
	frappe.db.commit()

def is_woocommerce_enabled():
	woocommerce_settings = frappe.get_doc("WooCommerce Config")
	if not woocommerce_settings.enable_woocommerce:
		return False
	try:
		woocommerce_settings.validate()
	except woocommerceSetupError:
		return False
	
	return True
	
LOG_STATUSES = ("Queued", "Error", "Success", "Started", "Warning")

def is_payment_required_error(e):
	"""True when WooCommerce answered 402 (account suspended); that must still stop the sync."""
	args = getattr(e, "args", None) or ()
	if not args:
		return False
	first = args[0]
	if isinstance(first, bytes):
		first = first.decode("utf-8", "ignore")
	return cstr(first).startswith("402") or first == 402

def make_woocommerce_log(title="Sync Log", status="Queued", method="sync_woocommerce", message=None, exception=False,
name=None, request_data={}):
	"""Write a woocommerce Log row. Never raises: a failure to log must not stop the sync."""
	try:
		_make_woocommerce_log(title, status, method, message, exception, name, request_data)
	except Exception:
		try:
			frappe.db.rollback()
			frappe.log_error(title="woocommerce log failed: {0}".format(cstr(title)[:100]),
				message="{0}\n\nOriginal message:\n{1}".format(frappe.get_traceback(), cstr(message)))
			frappe.db.commit()
		except Exception:
			pass

def _make_woocommerce_log(title, status, method, message, exception, name, request_data):
	if not name:
		name = frappe.db.get_value("woocommerce Log", {"status": "Queued"})

		if name:
			""" if name not provided by log calling method then fetch existing queued state log"""
			log = frappe.get_doc("woocommerce Log", name)

		else:
			""" if queued job is not found create a new one."""
			log = frappe.get_doc({"doctype":"woocommerce Log"}).insert(ignore_permissions=True)

		if exception:
			frappe.db.rollback()
			log = frappe.get_doc({"doctype":"woocommerce Log"}).insert(ignore_permissions=True)

		log.message = message if message else frappe.get_traceback()
		# title is sometimes an exception object; callers rely on it being stringified here
		log.title = cstr(title)[0:140] or "Sync Log"
		log.method = method
		log.status = status if status in LOG_STATUSES else "Error"
		log.request_data= json.dumps(request_data, default=str)

		log.save(ignore_permissions=True)
		frappe.db.commit()

def send_alert(subject, message):
	"""E-mail WooCommerce Config.alert_email; the same subject at most once every 6 hours."""
	recipient = frappe.db.get_single_value("WooCommerce Config", "alert_email")
	key = "woocommerce_alert|{0}".format(subject)
	if not recipient or frappe.cache().get_value(key, expires=True):
		return False
	frappe.cache().set_value(key, 1, expires_in_sec=6 * 3600)
	frappe.sendmail(recipients=[recipient], subject="{0} ({1})".format(subject, frappe.local.site),
		message="<p>{0}</p><p><a href=\"{1}\">{1}</a></p>".format(
			frappe.utils.escape_html(cstr(message)), frappe.utils.get_url("/woocommerce")))
	frappe.db.commit()
	return True

def get_log_retention_days():
	# raw value: get_single_value casts a never-saved Int to 0, which would mean "keep all"
	raw = frappe.db.sql("""SELECT `value` FROM `tabSingles`
		WHERE `doctype` = 'WooCommerce Config' AND `field` = 'log_retention_days'""")
	return cint(raw[0][0]) if raw and raw[0][0] not in (None, "") else 30

def delete_old_woocommerce_logs():
	"""Daily: delete woocommerce Log rows older than WooCommerce Config.log_retention_days
	(default 30, 0 = keep). Deleted in chunks so a large backlog does not hold long locks."""
	days = get_log_retention_days()
	if days <= 0:
		return 0
	cutoff = add_days(nowdate(), -days)
	deleted = 0
	while True:
		frappe.db.sql("DELETE FROM `tabwoocommerce Log` WHERE creation < %s LIMIT 5000", cutoff)
		count = frappe.db._cursor.rowcount
		frappe.db.commit()
		deleted += count
		if count < 5000:
			break
	return deleted
