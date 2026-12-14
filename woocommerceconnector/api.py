# -*- coding: utf-8 -*-
# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from __future__ import unicode_literals
import frappe
from frappe import _
from .exceptions import woocommerceError
from .sync_orders import sync_orders, close_synced_woocommerce_orders
from .sync_customers import sync_customers
from .sync_products import sync_products, update_item_stock_qty
from .store_check import SYNC_STATE_KEY, after_sync, set_state
from .utils import disable_woocommerce_sync_on_exception, make_woocommerce_log, is_payment_required_error
from frappe.utils.background_jobs import enqueue

@frappe.whitelist()
def check_hourly_sync():
    woocommerce_settings = frappe.get_doc("WooCommerce Config")
    if woocommerce_settings.hourly_sync == 1:
        sync_woocommerce()

@frappe.whitelist()
def sync_woocommerce():
    """Enqueue longjob for syncing woocommerce"""
    woocommerce_settings = frappe.get_doc("WooCommerce Config")
    if woocommerce_settings.sync_timeout == 0:
        woocommerce_settings.sync_timeout = 1500
        woocommerce_settings.save()
    timeout = woocommerce_settings.sync_timeout or 1500
    # apply minimal timeout of 60 sec
    if timeout < 60:
        timeout = 60
    enqueue("woocommerceconnector.api.sync_woocommerce_resources", queue='long', timeout=timeout)
    frappe.msgprint(_("Queued for syncing. It may take a few minutes to an hour if this is your first sync."))

@frappe.whitelist()
def sync_woocommerce_resources():
    """One sync run, followed by a fresh look at the store for the dashboard."""
    set_state(SYNC_STATE_KEY, running=1, started_on=frappe.utils.now(),
        ttl=max(frappe.utils.cint(frappe.db.get_single_value("WooCommerce Config", "sync_timeout")), 60))
    try:
        problem = run_sync()
    finally:
        frappe.cache().delete_value(SYNC_STATE_KEY)
    if frappe.utils.cint(frappe.db.get_single_value("WooCommerce Config", "enable_woocommerce")) or problem:
        after_sync(failed=problem)

def run_sync():
    """Returns None when every stage finished, else what went wrong."""
    woocommerce_settings = frappe.get_doc("WooCommerce Config")
    problem = None

    make_woocommerce_log(title="Sync Job Queued", status="Queued", method=frappe.local.form_dict.cmd, message="Sync Job Queued")
    
    if woocommerce_settings.enable_woocommerce:
        make_woocommerce_log(title="Sync Job Started", status="Started", method=frappe.local.form_dict.cmd, message="Sync Job Started")
        try :
            validate_woocommerce_settings(woocommerce_settings)
            sync_start_time = frappe.utils.now()
            frappe.local.form_dict.count_dict = {}
            frappe.local.form_dict.count_dict["customers"] = 0
            frappe.local.form_dict.count_dict["products"] = 0
            frappe.local.form_dict.count_dict["orders"] = 0

            # Each stage runs on its own: a failure in one (e.g. a customer rejected by
            # validation) is logged and must not skip the stages after it, in particular
            # the stock push to the website.
            stages = [
                ("products", lambda: sync_products(woocommerce_settings.price_list, woocommerce_settings.warehouse,
                    True if woocommerce_settings.sync_items_from_woocommerce_to_erp == 1 else False)),
                ("customers", sync_customers),
                ("orders", sync_orders),
            ]
            # close_synced_woocommerce_orders() # DO NOT GLOBALLY CLOSE
            if woocommerce_settings.sync_item_qty_from_erpnext_to_woocommerce:
                stages.append(("stock", update_item_stock_qty))

            failed_stages = [name for name, stage in stages if not run_sync_stage(name, stage)]

            # Only move the sync window forward when every stage finished; otherwise the
            # next run picks up again from the same point.
            if not failed_stages:
                frappe.db.set_value("WooCommerce Config", None, "last_sync_datetime", sync_start_time)
                frappe.db.commit()
                make_woocommerce_log(title="Sync Completed", status="Success", method=frappe.local.form_dict.cmd,
                    message= "Updated {customers} customer(s), {products} item(s), {orders} order(s)".format(**frappe.local.form_dict.count_dict))
            else:
                problem = "Sync finished with errors in: {0}".format(", ".join(failed_stages))
                make_woocommerce_log(title=problem,
                    status="Error", method="sync_woocommerce_resources",
                    message="Stages that failed: {0}. The other stages ran. Updated {customers} customer(s), {products} item(s), {orders} order(s)".format(
                        ", ".join(failed_stages), **frappe.local.form_dict.count_dict))

        except Exception as e:
            problem = "The sync stopped: {0}".format(e)
            if is_payment_required_error(e):
                make_woocommerce_log(title="woocommerce has suspended your account", status="Error",
                    method="sync_woocommerce_resources", message=_("""woocommerce has suspended your account till
                    you complete the payment. We have disabled ERPNext woocommerce Sync. Please enable it once
                    your complete the payment at woocommerce."""), exception=True)

                disable_woocommerce_sync_on_exception()

            else:
                make_woocommerce_log(title="sync has terminated", status="Error", method="sync_woocommerce_resources",
                    message=frappe.get_traceback(), exception=True)
                    
    elif frappe.local.form_dict.cmd == "woocommerceconnector.api.sync_woocommerce":
        make_woocommerce_log(
            title="woocommerce connector is disabled",
            status="Error",
            method="sync_woocommerce_resources",
            message=_("""woocommerce connector is not enabled. Click on 'Connect to woocommerce' to connect ERPNext and your woocommerce store."""),
            exception=True)
    return problem

def run_sync_stage(name, stage):
    """Run one sync stage. Returns True on success; logs and returns False on error.
    A 402 (account suspended) is re-raised so the whole sync stops and gets disabled."""
    try:
        stage()
        frappe.db.commit()
        return True
    except Exception as e:
        if is_payment_required_error(e):
            raise
        make_woocommerce_log(title="sync stage '{0}' failed: {1}".format(name, e), status="Error",
            method="sync_woocommerce_resources", message=frappe.get_traceback(), exception=True)
        return False

def validate_woocommerce_settings(woocommerce_settings):
    """
        This will validate mandatory fields and access token or app credentials 
        by calling validate() of WooCommerce Config.
    """
    try:
        woocommerce_settings.save()
    except woocommerceError:
        disable_woocommerce_sync_on_exception()

@frappe.whitelist()
def get_log_status():
    log = frappe.db.sql("""select name, status from `tabwoocommerce Log` 
        order by modified desc limit 1""", as_dict=1)
    if log:
        if log[0].status=="Queued":
            message = _("Last sync request is queued")
            alert_class = "alert-warning"
        elif log[0].status=="Error":
            message = _("Last sync request was failed, check <a href='../desk#Form/woocommerce Log/{0}'> here</a>"
                .format(log[0].name))
            alert_class = "alert-danger"
        else:
            message = _("Last sync request was successful")
            alert_class = "alert-success"
            
        return {
            "text": message,
            "alert_class": alert_class
        }
        
@frappe.whitelist()
def sync_woocommerce_ids():
    "Enqueue longjob for syncing woocommerce"
    enqueue("woocommerceconnector.sync_products.add_w_id_to_erp", queue='long', timeout=1500)
    frappe.msgprint(_("Queued for syncing. It may take a few minutes to an hour if this is your first sync."))
