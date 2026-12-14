# -*- coding: utf-8 -*-
"""Daily full refresh of the website products ("stock map").

The hourly sync only pushes items whose Item / Item Price / Bin changed since the last
successful sync, so anything it missed (a failed run, a product edited on the website)
stays wrong forever. Once a day this compares every linked website product with
ERPNext and sends only the differences:

- regular price  = the ERPNext selling price valid today
- stock          = actual - reserved qty in the configured warehouses (manage_stock on)
- visibility     = products without an ERPNext price are moved to draft, and published
                   again once priced (only the ones this job hid)
"""
from __future__ import unicode_literals
import frappe
from frappe import _
from frappe.utils import cint, flt, cstr
from frappe.utils.background_jobs import enqueue
from .utils import make_woocommerce_log
from .woocommerce_requests import get_woocommerce_items, post_request
from .sync_products import get_item_website_price, get_price_visibility_change, update_item_stock

BATCH_SIZE = 100  # WooCommerce batch endpoint limit


def daily_refresh_website_products():
    settings = frappe.get_doc("WooCommerce Config")
    if not (settings.enable_woocommerce and settings.woocommerce_url):
        return
    refresh_website_products()
    # show the corrected values on the dashboard instead of waiting for the next hourly read
    from .store_check import run_check
    run_check(trigger="Daily refresh")


@frappe.whitelist()
def refresh_website_products_now():
    frappe.only_for("System Manager")
    enqueue("woocommerceconnector.website_refresh.refresh_website_products", queue="long", timeout=3000)
    frappe.msgprint(_("Website product refresh queued. Check the woocommerce Log for the result."))


def get_refresh_warehouses(settings):
    warehouses = [settings.warehouse] + [w.warehouse for w in (settings.get("warehouses") or [])]
    return list(dict.fromkeys(w for w in warehouses if w))


def get_website_stock_qty(item_code, warehouses):
    if not warehouses:
        return 0
    qty = frappe.db.sql("""SELECT SUM(actual_qty - reserved_qty) FROM `tabBin`
        WHERE item_code = %s AND warehouse IN %s""", (item_code, tuple(warehouses)))[0][0]
    return cint(qty)


def build_product_update(product, price, qty=None):
    """Fields to send for one website product, or {} when it already matches ERPNext.
    qty=None means stock is not synced for this item."""
    update = {}
    if price and abs(flt(product.get("regular_price")) - flt(price)) > 0.001:
        update["regular_price"] = "{0}".format(flt(price))
    if qty is not None and (not product.get("manage_stock")
            or product.get("stock_quantity") is None or cint(product.get("stock_quantity")) != qty):
        update["manage_stock"] = True
        update["stock_quantity"] = qty
    update.update(get_price_visibility_change(bool(price), product))
    if update:
        update["id"] = product["id"]
    return update


def refresh_website_products():
    settings = frappe.get_doc("WooCommerce Config")
    warehouses = get_refresh_warehouses(settings)
    sync_stock = cint(settings.sync_item_qty_from_erpnext_to_woocommerce)

    try:
        # all statuses (published, draft, private), not only the recently modified ones
        products = {cint(p.get("id")): p for p in get_woocommerce_items(ignore_filter_conditions=True)}
    except Exception as e:
        make_woocommerce_log(title="website refresh: could not read products: {0}".format(e), status="Error",
            method="refresh_website_products", message=frappe.get_traceback(), exception=True)
        return

    items = frappe.get_all("Item",
        filters=[["sync_with_woocommerce", "=", 1], ["disabled", "=", 0], ["woocommerce_product_id", "is", "set"]],
        fields=["name", "item_code", "variant_of", "has_variants", "woocommerce_product_id", "sync_qty_with_woocommerce"])

    updates, missing, hidden, republished, variant_errors = [], [], [], [], []
    linked_ids = set()
    for item in items:
        product_id = cint(item.woocommerce_product_id)
        if item.variant_of:
            # variations live under their parent product; keep the existing per-item push
            if sync_stock and item.sync_qty_with_woocommerce:
                try:
                    update_item_stock(item.item_code, settings, force=True)
                except Exception as e:
                    variant_errors.append("{0}: {1}".format(item.item_code, e))
            continue
        linked_ids.add(product_id)
        product = products.get(product_id)
        if not product:
            missing.append("{0} (website id {1})".format(item.item_code, product_id))
            continue
        if item.has_variants:
            continue  # price/stock of a variable product sit on its variations
        price = get_item_website_price(item.item_code, settings.price_list)
        qty = get_website_stock_qty(item.item_code, warehouses) if (sync_stock and item.sync_qty_with_woocommerce) else None
        update = build_product_update(product, price, qty)
        if update:
            updates.append(update)
            if update.get("status") == "draft":
                hidden.append(item.item_code)
            elif update.get("status") == "publish":
                republished.append(item.item_code)

    failed = send_batch_updates(updates)

    unlinked = ["{0} | SKU {1} | {2}".format(p.get("id"), p.get("sku") or "-", cstr(p.get("name"))[:60])
        for pid, p in sorted(products.items()) if pid not in linked_ids and p.get("status") == "publish"]
    unpriced = [i.item_code for i in items if not i.variant_of and not i.has_variants
        and cint(i.woocommerce_product_id) in products and not get_item_website_price(i.item_code, settings.price_list)]

    lines = [
        "Website products read: {0}. ERPNext items linked: {1}.".format(len(products), len(items)),
        "Products updated: {0} (failed: {1}).".format(len(updates) - len(failed), len(failed)),
        "Hidden now (no ERPNext price): {0}".format(", ".join(hidden) or "-"),
        "Published again (priced now): {0}".format(", ".join(republished) or "-"),
        "",
        "Items without a '{0}' price (kept hidden on the website): {1}".format(settings.price_list, len(unpriced)),
    ] + unpriced + [
        "",
        "Published website products not linked to any ERPNext item (never updated by ERPNext): {0}".format(len(unlinked)),
    ] + unlinked
    if missing:
        lines += ["", "Linked items whose website product no longer exists: {0}".format(len(missing))] + missing
    if failed:
        lines += ["", "Update errors:"] + failed
    if variant_errors:
        lines += ["", "Variant stock errors:"] + variant_errors

    make_woocommerce_log(title="Website product refresh: {0} updated, {1} errors".format(
            len(updates) - len(failed), len(failed) + len(variant_errors)),
        status="Error" if (failed or variant_errors) else "Success",
        method="refresh_website_products", message="\n".join(lines))
    return {"updated": len(updates) - len(failed), "failed": failed, "hidden": hidden,
        "republished": republished, "unpriced": unpriced, "unlinked": unlinked, "missing": missing}


def send_batch_updates(updates):
    """POST products/batch in chunks; returns a list of "id: error" strings."""
    failed = []
    for start in range(0, len(updates), BATCH_SIZE):
        chunk = updates[start:start + BATCH_SIZE]
        try:
            response = post_request("products/batch", {"update": chunk})
        except Exception as e:
            failed.extend("{0}: {1}".format(u["id"], e) for u in chunk)
            continue
        results = response.get("update") if isinstance(response, dict) else None
        if results is None:
            failed.extend("{0}: {1}".format(u["id"], cstr(response)[:200]) for u in chunk)
            continue
        for result in results:
            error = result.get("error") if isinstance(result, dict) else None
            if error:
                failed.append("{0}: {1}".format(result.get("id"), error.get("message") or error))
    return failed
