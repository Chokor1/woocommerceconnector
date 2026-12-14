# -*- coding: utf-8 -*-
"""Compare the store with ERPNext.

run_check() reads every store product and the recent orders and keeps a copy
(WooCommerce Store Product / WooCommerce Store Order). Everything the dashboard shows
is that copy compared, at the moment of looking, with ERPNext's live price and stock,
using the same rules as the sync itself:

- price = get_item_website_price()'s rule (general Item Price valid today, stock UOM)
- stock = actual - reserved qty in the WooCommerce Config warehouses
- SKU   = Item.stock_keeping_unit, or the item code
"""
from __future__ import unicode_literals

import html
import json
import re
import time

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, get_datetime, now_datetime, nowdate
from woocommerce import API

from .exceptions import woocommerceError
from .sync_products import HIDDEN_NO_PRICE_META
from .utils import make_woocommerce_log, send_alert
from .website_refresh import get_refresh_warehouses

PER_PAGE = 100
PRICE_TOLERANCE = 0.001  # same as website_refresh.build_product_update
ORDER_DAYS = 90
HISTORY_DAYS = 120
CHECK_STATE_KEY = "woocommerce_check_state"
SYNC_STATE_KEY = "woocommerce_sync_state"

PRODUCT_FIELDS = ("id,name,sku,status,type,regular_price,sale_price,manage_stock,stock_quantity,"
    "stock_status,permalink,images,image,date_modified,parent_id,meta_data")
ORDER_FIELDS = ("id,number,status,date_created,total,currency,payment_method_title,billing,line_items")

# An order in one of these states is not a sale (yet), so a missing Sales Order is normal.
NOT_A_SALE = ("pending", "cancelled", "failed", "refunded", "trash", "checkout-draft")

CONFLICTS = ("broken_link", "duplicate_link", "sku_mismatch", "duplicate_sku", "disabled_live", "sync_off")
STOCK_ISSUES = ("stock_over", "stock_under", "stock_untracked")
PRICE_ISSUES = ("price_low", "price_high")


# ---------------------------------------------------------------------------
# Talking to the store
# ---------------------------------------------------------------------------

class StoreError(woocommerceError):
    pass


def get_client(timeout=60):
    settings = frappe.get_doc("WooCommerce Config")
    if not settings.woocommerce_url:
        raise StoreError(_("The store address is empty in WooCommerce Config"))
    return API(
        url=settings.woocommerce_url,
        consumer_key=settings.api_key,
        consumer_secret=settings.get_password(fieldname="api_secret", raise_exception=False),
        verify_ssl=bool(cint(settings.verify_ssl)),
        wp_api=True,
        version="wc/v3",
        timeout=timeout,
    )


def store_request(method, path, data=None, client=None):
    """One call that either returns the parsed answer (and headers) or raises StoreError
    with a message a person can act on."""
    client = client or get_client()
    try:
        response = getattr(client, method)(path) if data is None else getattr(client, method)(path, data)
    except Exception as e:
        raise StoreError(_("The store did not answer: {0}").format(short_network_error(e)))
    try:
        body = response.json()
    except ValueError:
        raise StoreError(_("The store answered {0} with a page instead of data (a firewall or maintenance page?)").format(
            response.status_code))
    if not 200 <= response.status_code < 300:
        message = body.get("message") if isinstance(body, dict) else None
        if response.status_code in (401, 403):
            raise StoreError(_("The store refused the API key ({0}): {1}").format(response.status_code, message or "-"))
        raise StoreError(_("The store answered {0}: {1}").format(response.status_code, message or cstr(body)[:200]))
    return body, response.headers


def short_network_error(e):
    name, text = type(e).__name__, cstr(e)
    if "NameResolution" in text or "Name or service not known" in text or "getaddrinfo" in text:
        return _("its address could not be found")
    if "Timeout" in name or "timed out" in text:
        return _("it took too long")
    if "refused" in text:
        return _("connection refused")
    if "SSL" in name or "CERTIFICATE" in text:
        return _("its SSL certificate was not accepted")
    return "{0}: {1}".format(name, text[:140])


def read_all(path, client):
    """Every page of a list. Raises when the pages do not add up to the total the store
    announced: half a catalogue would show hundreds of false 'missing' products."""
    rows, page, seen = [], 1, set()
    joiner = "&" if "?" in path else "?"
    while True:
        body, headers = store_request("get", "{0}{1}per_page={2}&page={3}&orderby=id&order=asc".format(
            path, joiner, PER_PAGE, page), client=client)
        if not isinstance(body, list):
            raise StoreError(_("The store sent something other than a list for {0}").format(path.split("?")[0]))
        for row in body:
            if row.get("id") not in seen:
                seen.add(row.get("id"))
                rows.append(row)
        if page >= cint(headers.get("X-WP-TotalPages") or 1):
            break
        page += 1
    total = headers.get("X-WP-Total")
    if total is not None and len(rows) < cint(total):
        raise StoreError(_("The store announced {0} records but sent {1}").format(total, len(rows)))
    return rows


def read_products(client):
    products = read_all("products?status=any&_fields={0}".format(PRODUCT_FIELDS), client)
    variations = []
    for product in products:
        if product.get("type") == "variable":
            for variation in read_all("products/{0}/variations?_fields={1}".format(product["id"], PRODUCT_FIELDS), client):
                variation.update({"type": "variation", "parent_id": product["id"]})
                variation.setdefault("name", product.get("name"))
                variations.append(variation)
    return products + variations


def read_orders(client):
    after = add_days(nowdate(), -ORDER_DAYS)
    return read_all("orders?status=any&after={0}T00:00:00&_fields={1}".format(after, ORDER_FIELDS), client)


# ---------------------------------------------------------------------------
# The saved copy
# ---------------------------------------------------------------------------

def product_values(product, checked_on=None):
    images = product.get("images") or ([product["image"]] if product.get("image") else [])
    meta = product.get("meta_data") or []
    return {
        "product_id": cstr(product.get("id")),
        "parent_id": cstr(product.get("parent_id") or ""),
        "product_type": product.get("type") or ("variation" if product.get("parent_id") else "simple"),
        "sku": html.unescape(cstr(product.get("sku"))).strip()[:140],
        "product_name": html.unescape(cstr(product.get("name"))),
        "status": product.get("status"),
        "regular_price": flt(product.get("regular_price")),
        "sale_price": flt(product.get("sale_price")),
        # a variation answers "parent" when the parent product holds the stock
        "manage_stock": 1 if product.get("manage_stock") is True else 0,
        "stock_quantity": cint(product.get("stock_quantity")),
        "stock_status": product.get("stock_status"),
        "permalink": product.get("permalink"),
        "image": (images[0] or {}).get("src") if images else None,
        "store_modified": store_datetime(product.get("date_modified")),
        "hidden_by_erp": 1 if any(m.get("key") == HIDDEN_NO_PRICE_META and cstr(m.get("value")) == "1" for m in meta) else 0,
        "checked_on": checked_on or now_datetime(),
    }


def order_values(order, checked_on=None):
    billing = order.get("billing") or {}
    name = "{0} {1}".format(billing.get("first_name") or "", billing.get("last_name") or "").strip()
    return {
        "order_id": cstr(order.get("id")),
        "order_number": cstr(order.get("number") or order.get("id")),
        "status": order.get("status"),
        "placed_on": store_datetime(order.get("date_created")),
        "customer_name": (name or cstr(billing.get("company")))[:140],
        "total": flt(order.get("total")),
        "currency": order.get("currency"),
        "payment_method": cstr(order.get("payment_method_title"))[:140],
        "lines_json": json.dumps([{
            "product_id": cstr(line.get("variation_id") or line.get("product_id") or ""),
            "parent_id": cstr(line.get("product_id") or ""),
            "sku": line.get("sku"), "name": html.unescape(cstr(line.get("name"))),
            "qty": flt(line.get("quantity")), "total": flt(line.get("total")),
        } for line in order.get("line_items") or []]),
        "checked_on": checked_on or now_datetime(),
    }


def store_datetime(value):
    try:
        return get_datetime(cstr(value).replace("T", " ")) if value else None
    except Exception:
        return None


def replace_table(doctype, key, rows):
    """Swap the whole copy in one transaction, so a reader never sees half of it."""
    table = "`tab{0}`".format(doctype)
    frappe.db.sql("DELETE FROM {0}".format(table))
    if not rows:
        return
    now = now_datetime()
    columns = ["name", "owner", "modified_by", "creation", "modified", "docstatus", "idx"] + list(rows[0])
    for start in range(0, len(rows), 200):
        chunk = rows[start:start + 200]
        values = []
        for row in chunk:
            values += [row[key], "Administrator", "Administrator", now, now, 0, 0] + list(row.values())
        frappe.db.sql("INSERT INTO {0} ({1}) VALUES {2}".format(table, ", ".join("`%s`" % c for c in columns),
            ", ".join(["({0})".format(", ".join(["%s"] * len(columns)))] * len(chunk))), values)


def save_product(product):
    """Update the copy of one product with what the store just answered."""
    values = product_values(product)
    name = values["product_id"]
    if frappe.db.exists("WooCommerce Store Product", name):
        if not values["parent_id"]:
            values.pop("parent_id")
        if not product.get("type"):
            values.pop("product_type")  # variation answers carry no type
        frappe.db.set_value("WooCommerce Store Product", name, values)
    else:
        doc = frappe.get_doc(dict(values, doctype="WooCommerce Store Product"))
        doc.insert(ignore_permissions=True)


# ---------------------------------------------------------------------------
# The check
# ---------------------------------------------------------------------------

def set_state(key, **state):
    frappe.cache().set_value(key, state, expires_in_sec=state.pop("ttl", 3600))


def get_state(key):
    return frappe.cache().get_value(key, expires=True) or {}


def run_check(trigger="Manual"):
    """Read the store, save the copy, record the result. Never raises."""
    lock = frappe.cache().lock("{0}|woocommerce_check".format(frappe.conf.db_name), timeout=900, blocking_timeout=180)
    if not lock.acquire():
        return None
    started = time.time()
    set_state(CHECK_STATE_KEY, running=1, started_on=cstr(now_datetime()), ttl=900)
    check = {"doctype": "WooCommerce Sync Check", "checked_on": now_datetime(), "trigger_source": trigger}
    try:
        client = get_client()
        products = read_products(client)
        if not products and frappe.db.count("WooCommerce Store Product"):
            raise StoreError(_("The store sent an empty catalogue; the previous copy was kept"))
        orders = read_orders(client)
        checked_on = now_datetime()
        replace_table("WooCommerce Store Product", "product_id", [product_values(p, checked_on) for p in products])
        handled = dict(frappe.db.sql("""SELECT order_id, handled_by FROM `tabWooCommerce Store Order`
            WHERE IFNULL(handled_by, '') != ''"""))
        replace_table("WooCommerce Store Order", "order_id",
            [dict(order_values(o, checked_on), handled_by=handled.get(cstr(o.get("id")))) for o in orders])
        frappe.db.commit()
        check.update(check_counts())
        check.update({"status": "OK", "checked_on": checked_on})
    except Exception as e:
        frappe.db.rollback()
        if not isinstance(e, StoreError):
            frappe.log_error(frappe.get_traceback(), "WooCommerce store check failed")
        check.update({"status": "Failed", "error": cstr(e)[:500]})
    finally:
        try:
            lock.release()
        except Exception:
            pass
        frappe.cache().delete_value(CHECK_STATE_KEY)
    check["duration"] = round(time.time() - started, 1)
    doc = frappe.get_doc(check).insert(ignore_permissions=True)
    frappe.db.sql("DELETE FROM `tabWooCommerce Sync Check` WHERE checked_on < %s", add_days(nowdate(), -HISTORY_DAYS))
    frappe.db.commit()
    return doc


def check_counts():
    comparison = Comparison()
    counts = comparison.counts()
    orders = compare_orders(comparison)
    return {
        "store_products": counts["store"], "linked": counts["linked"], "in_sync": counts["in_sync"],
        "stock_different": counts["stock"], "price_different": counts["price"], "conflicts": counts["conflicts"],
        "only_erp": counts["only_erp"], "only_store": counts["only_store"],
        "orders_missing": sum(1 for o in orders if o["state"] in ("due", "lost")),
    }


def after_sync(failed=None):
    """End of every hourly sync: look at the store again, correct what the sync left
    different (when switched on), and tell someone about problems. Never raises."""
    try:
        check = run_check(trigger="After sync")
        if check and check.status == "OK" and cint(frappe.db.get_single_value("WooCommerce Config", "auto_correct_differences")):
            auto_correct()
        if failed:
            send_alert(_("WooCommerce sync problem"), failed)
        if check and check.status == "OK" and check.orders_missing:
            send_alert(_("WooCommerce orders not imported"),
                _("{0} store order(s) have no Sales Order in ERPNext. Open the WooCommerce dashboard, Orders.").format(check.orders_missing))
    except Exception:
        frappe.db.rollback()
        frappe.log_error(frappe.get_traceback(), "WooCommerce after-sync check failed")


def auto_correct():
    rows = [r for r in Comparison().rows if r["item_code"] and r["product_id"] and r["sync"]
        and not r["disabled"] and "stuck" in (r["stock_timing"], r["price_timing"])]
    codes = [r["item_code"] for r in rows]
    for start in range(0, len(codes), PER_PAGE):
        push_items(codes[start:start + PER_PAGE], source=_("Automatic correction"))


# ---------------------------------------------------------------------------
# ERPNext side, in bulk
# ---------------------------------------------------------------------------

def get_prices(price_list, item_codes=None):
    """{item_code: {rate, valid_from, modified}}: get_item_website_price() for many items."""
    prices = {}
    condition = "AND ip.item_code IN %(items)s" if item_codes else ""
    for row in frappe.db.sql("""
        SELECT ip.item_code, ip.price_list_rate AS rate, ip.valid_from, ip.modified
        FROM `tabItem Price` ip
        JOIN `tabItem` i ON i.name = ip.item_code
        WHERE ip.price_list = %(price_list)s
          AND IFNULL(ip.customer, '') = '' AND IFNULL(ip.supplier, '') = ''
          AND IFNULL(ip.uom, '') IN ('', i.stock_uom)
          AND (ip.valid_from IS NULL OR ip.valid_from <= CURDATE())
          AND (ip.valid_upto IS NULL OR ip.valid_upto >= CURDATE())
          AND ip.price_list_rate > 0 {0}
        ORDER BY ip.valid_from DESC, ip.modified DESC""".format(condition),
            {"price_list": price_list, "items": tuple(item_codes or [])}, as_dict=True):
        prices.setdefault(row.item_code, row)
    return prices


def get_stock(warehouses):
    """{item_code: {actual, reserved, modified}} over the configured warehouses."""
    if not warehouses:
        return {}
    return {row.item_code: row for row in frappe.db.sql("""
        SELECT item_code, SUM(actual_qty) AS actual, SUM(reserved_qty) AS reserved, MAX(modified) AS modified
        FROM `tabBin` WHERE warehouse IN %s GROUP BY item_code""", (tuple(warehouses),), as_dict=True)}


def normal(code):
    return cstr(code).strip().upper()


def loose(code):
    return re.sub(r"[^A-Z0-9]", "", normal(code))


class Comparison(object):
    """One row per linked pair, per store product without an item, and per item that
    could be on the store but is not."""

    def __init__(self):
        self.settings = s = frappe.get_doc("WooCommerce Config")
        self.warehouses = get_refresh_warehouses(s)
        self.stock_on = cint(s.sync_item_qty_from_erpnext_to_woocommerce)
        self.hourly = bool(cint(s.hourly_sync))
        self.last_sync = get_datetime(s.last_sync_datetime) if s.last_sync_datetime else None
        self.prices = get_prices(s.price_list)
        self.stock = get_stock(self.warehouses)
        self.products = {p.product_id: p for p in frappe.get_all("WooCommerce Store Product", fields=["*"], limit_page_length=0)}
        self.has_copy = bool(self.products)
        self.items = frappe.db.sql("""
            SELECT name, item_name, item_group, brand, disabled, is_sales_item, has_variants, variant_of, modified,
                IFNULL(sync_with_woocommerce, 0) AS sync, IFNULL(sync_qty_with_woocommerce, 0) AS sync_qty,
                IFNULL(woocommerce_product_id, '') AS pid, IFNULL(woocommerce_variant_id, '') AS vid,
                IFNULL(stock_keeping_unit, '') AS sku
            FROM `tabItem`""", as_dict=True)
        self.build()

    # -- rows ---------------------------------------------------------------
    def build(self):
        self.rows = []
        linked_products, holders = set(), {}
        linked = [i for i in self.items if i.pid not in ("", "0")]
        for item in linked:
            item.target = self.target_id(item)
            if not item.disabled:
                holders.setdefault(item.target, []).append(item.name)
        sku_holders = {}
        for p in self.products.values():
            if normal(p.sku):
                sku_holders.setdefault(normal(p.sku), []).append(p.product_id)

        for item in linked:
            product = self.products.get(item.target)
            if product:
                linked_products.add(product.product_id)
                if product.parent_id:
                    linked_products.add(product.parent_id)
            self.rows.append(self.linked_row(item, product, holders, sku_holders))

        # store products nobody is linked to, with the item they most likely are
        free_exact, free_loose = {}, {}
        for item in self.items:
            if item.pid in ("", "0"):
                for code in (item.name, item.sku):
                    if normal(code):
                        free_exact.setdefault(normal(code), item)
                        if len(loose(code)) >= 5:
                            free_loose.setdefault(loose(code), item)
        taken = {normal(i.name): i for i in linked}
        for product in self.products.values():
            if product.product_id not in linked_products:
                self.rows.append(self.store_row(product, free_exact, free_loose, taken))

        for item in self.items:
            if item.pid not in ("", "0") or item.disabled:
                continue
            row = self.erp_row(item)
            if row:
                self.rows.append(row)

    def target_id(self, item):
        """The store record this item updates. A variant's variation id is kept in either
        field, depending on which button linked it."""
        if item.variant_of:
            for candidate in (item.vid, item.pid):
                product = self.products.get(candidate)
                if product and product.product_type == "variation":
                    return candidate
        return item.pid

    def base(self, item=None, product=None):
        price = self.prices.get(item.name) if item else None
        bin_ = self.stock.get(item.name) if item else None
        return {
            "item_code": item.name if item else None, "item_name": item.item_name if item else None,
            "item_group": item.item_group if item else None, "brand": item.brand if item else None,
            "disabled": cint(item.disabled) if item else 0, "sync": cint(item.sync) if item else 0,
            "sync_qty": cint(item.sync_qty) if item else 0, "template": cint(item.has_variants) if item else 0,
            "erp_price": flt(price.rate) if price else 0,
            # truncated like the sync does it (get_website_stock_qty)
            "erp_qty": cint(flt(bin_.actual) - flt(bin_.reserved)) if bin_ else 0,
            "product_id": product.product_id if product else (item.target if item and item.get("target") else None),
            "on_store": 1 if product else 0,
            "store_name": product.product_name if product else None, "sku": product.sku if product else None,
            "status": product.status if product else None, "type": product.product_type if product else None,
            "link": product.permalink if product else None,
            "store_price": flt(product.regular_price) if product else None,
            "sale_price": flt(product.sale_price) if product else None,
            "store_qty": cint(product.stock_quantity) if product and product.manage_stock else None,
            "issues": [], "stock_timing": None, "price_timing": None, "kind": "linked",
        }

    def linked_row(self, item, product, holders, sku_holders):
        row = self.base(item, product)
        issues = row["issues"]
        if len(holders.get(item.target, [])) > 1 and not item.disabled:
            issues.append("duplicate_link")
            row["shared_with"] = [n for n in holders[item.target] if n != item.name]
        if not product:
            if not item.disabled and self.has_copy:
                issues.insert(0, "broken_link")
            return row

        live = product.status == "publish" or (product.product_type == "variation"
            and (self.products.get(product.parent_id) or {}).get("status") == "publish")
        row["live"] = 1 if live else 0
        if item.disabled:
            # fine when an active item has taken the product over
            if live and not holders.get(item.target):
                issues.append("disabled_live")
            return row
        if not item.sync and live:
            issues.append("sync_off")
        if normal(product.sku) != normal(item.sku or item.name) and not item.has_variants:
            issues.append("sku_mismatch")
            owner = [p for p in sku_holders.get(normal(item.sku or item.name), []) if p != product.product_id]
            if owner:
                row["sku_owner"] = owner[0]
        if normal(product.sku) and len(sku_holders.get(normal(product.sku), [])) > 1:
            issues.append("duplicate_sku")
        if item.has_variants or product.product_type == "variable":
            return row  # price and stock sit on the variations

        if not row["erp_price"]:
            issues.append("no_price")
        else:
            diff = row["store_price"] - row["erp_price"]
            if abs(diff) > PRICE_TOLERANCE:
                issues.append("price_low" if diff < 0 else "price_high")
                price = self.prices[item.name]
                row["price_timing"] = self.timing(item, price.modified, cint(self.settings.if_not_exists_create_item_to_woocommerce))
            if row["sale_price"] and row["sale_price"] < row["erp_price"] - PRICE_TOLERANCE:
                issues.append("promotion")

        if self.stock_on and item.sync_qty:
            if row["store_qty"] is None:
                issues.append("stock_untracked")
            elif row["store_qty"] != row["erp_qty"]:
                issues.append("stock_over" if row["store_qty"] > row["erp_qty"] else "stock_under")
            if set(issues) & set(STOCK_ISSUES):
                bin_ = self.stock.get(item.name)
                row["stock_timing"] = self.timing(item, bin_.modified if bin_ else None, True)
        elif self.stock_on and row["store_qty"] != row["erp_qty"]:
            issues.append("stock_sync_off")  # different on purpose or forgotten: shown, never sent
            row["stock_timing"] = "off"

        if not live and row["erp_price"] and row["erp_qty"] > 0:
            issues.append("hidden_sellable")
        return row

    def timing(self, item, changed_on, stage_on):
        """What will happen to a difference if nobody does anything:
        next_sync = ERPNext changed after the last sync, the next one sends it
        stuck     = the hourly sync does not see it (it only looks at changes)
        off       = nothing sends it automatically"""
        if not item.sync or not cint(self.settings.enable_woocommerce):
            return "off"
        if self.hourly and stage_on and changed_on and self.last_sync and get_datetime(changed_on) > self.last_sync:
            return "next_sync"
        return "stuck"

    def store_row(self, product, free_exact, free_loose, taken):
        row = self.base(None, product)
        row.update({"kind": "only_store", "live": 1 if product.status == "publish" else 0})
        match = free_exact.get(normal(product.sku))
        exact = bool(match)
        if not match and len(loose(product.sku)) >= 5:
            match = free_loose.get(loose(product.sku))
        if match:
            row["match"] = {"item_code": match.name, "item_name": match.item_name, "disabled": cint(match.disabled), "exact": exact}
        elif normal(product.sku) in taken:
            other = taken[normal(product.sku)]
            row["taken_by"] = {"item_code": other.name, "product_id": other.target}
        return row

    def erp_row(self, item):
        row = self.base(item)
        row["kind"] = "only_erp"
        if item.sync and not item.variant_of:
            row["issues"].append("to_create")
            return row
        if not item.sync and item.is_sales_item and not item.has_variants and not item.variant_of and row["erp_qty"] > 0:
            row["issues"].append("candidate")
            return row
        return None

    # -- totals -------------------------------------------------------------
    def counts(self):
        c = {k: 0 for k in ("linked", "in_sync", "stock", "price", "conflicts", "hidden", "hidden_sellable", "no_price",
            "only_erp", "only_store", "only_store_live", "matches", "to_create", "candidates", "waiting", "stuck",
            "oversell", "cheap", "disabled_live", "broken_link", "promotion", "different", "retired")}
        c["store"] = sum(1 for p in self.products.values() if p.product_type != "variation")
        c["store_live"] = sum(1 for p in self.products.values() if p.product_type != "variation" and p.status == "publish")
        c["oversell_units"], c["cheap_amount"] = 0, 0
        for r in self.rows:
            issues = set(r["issues"])
            if r["kind"] == "only_store":
                c["only_store"] += 1
                c["only_store_live"] += r["live"]
                c["matches"] += 1 if r.get("match") and not r["match"]["disabled"] else 0
                continue
            if r["kind"] == "only_erp":
                c["only_erp"] += 1
                c["to_create" if "to_create" in issues else "candidates"] += 1
                continue
            if r["disabled"] and not issues:
                c["retired"] += 1  # disabled in ERPNext and not shown on the store: finished with
                continue
            c["linked"] += 1
            stock, price = issues & set(STOCK_ISSUES + ("stock_sync_off",)), issues & set(PRICE_ISSUES)
            conflict = issues & set(CONFLICTS)
            c["stock"] += bool(stock)
            c["price"] += bool(price)
            c["conflicts"] += bool(conflict)
            c["different"] += bool((stock or price) and not conflict)
            c["in_sync"] += bool(r["on_store"] and not stock and not price and not conflict)
            c["hidden"] += bool(r["on_store"] and not r.get("live") and not r["disabled"])
            for key in ("hidden_sellable", "no_price", "disabled_live", "broken_link", "promotion"):
                c[key] += key in issues
            timings = (r["stock_timing"], r["price_timing"])
            if "stuck" in timings or "off" in timings:
                c["stuck"] += 1
            elif "next_sync" in timings:
                c["waiting"] += 1
            if r.get("live") and ("stock_over" in issues or ("stock_untracked" in issues and r["erp_qty"] <= 0)):
                c["oversell"] += 1
                c["oversell_units"] += (r["store_qty"] or 0) - max(r["erp_qty"], 0) if "stock_over" in issues else 0
            if r.get("live") and "price_low" in issues:
                c["cheap"] += 1
                c["cheap_amount"] += r["erp_price"] - r["store_price"]
        return c

    def row_for(self, item_code):
        for row in self.rows:
            if row["item_code"] == item_code:
                return row


# ---------------------------------------------------------------------------
# Orders
# ---------------------------------------------------------------------------

def compare_orders(comparison=None):
    """Store orders beside their Sales Order. state:
    imported | due (the next sync imports it) | lost (closed on the store, never imported)
    | cancelled (cancelled on the store, Sales Order still active) | different (totals) | not_due
    | handled (someone marked the problem as dealt with)"""
    due_statuses = [r.status for r in frappe.get_all("WooCommerce SO Status", fields=["status"])] or ["processing"]
    orders = frappe.get_all("WooCommerce Store Order", fields=["*"], order_by="placed_on desc", limit_page_length=0)
    sales_orders = {}
    if orders:
        for so in frappe.get_all("Sales Order", filters={"woocommerce_order_id": ["in", [o.order_id for o in orders]]},
                fields=["name", "woocommerce_order_id", "docstatus", "status", "grand_total", "currency", "per_billed", "per_delivered"],
                order_by="docstatus asc, creation asc", limit_page_length=0):
            current = sales_orders.get(so.woocommerce_order_id)
            if not current or current.docstatus == 2 or so.docstatus == 1:
                sales_orders[so.woocommerce_order_id] = so
    known = {i.pid for i in comparison.items if i.pid} | {i.vid for i in comparison.items if i.vid} if comparison else set(
        frappe.db.sql_list("SELECT woocommerce_product_id FROM `tabItem` WHERE IFNULL(woocommerce_product_id, '') != ''"))
    result = []
    for order in orders:
        so = sales_orders.get(order.order_id)
        lines = json.loads(order.lines_json or "[]")
        unknown = [l for l in lines if l["product_id"] not in known and l["parent_id"] not in known]
        row = {k: order[k] for k in ("order_id", "order_number", "status", "placed_on", "customer_name", "total", "currency", "payment_method", "handled_by")}
        row.update({"lines": lines, "unknown": [l["sku"] or l["name"] for l in unknown],
            "sales_order": so.name if so else None, "so_status": so.status if so else None,
            "so_total": so.grand_total if so else None, "billed": so.per_billed if so else None,
            "delivered": so.per_delivered if so else None})
        if so:
            if order.status in ("cancelled", "refunded", "failed") and so.docstatus == 1 and so.status != "Closed":
                row["state"] = "cancelled"
            elif so.docstatus == 2:
                row["state"] = "imported" if order.status in NOT_A_SALE else "so_cancelled"
            elif so.currency == order.currency and abs(flt(so.grand_total) - flt(order.total)) > 1:
                row["state"] = "different"
            else:
                row["state"] = "imported"
        elif order.status in due_statuses:
            row["state"] = "due"
        elif order.status in NOT_A_SALE or order.status != "completed":
            row["state"] = "not_due"
        else:
            row["state"] = "lost"
        if order.handled_by and row["state"] in ("due", "lost", "cancelled", "different", "so_cancelled"):
            row["state"] = "handled"
        result.append(row)
    return result


# ---------------------------------------------------------------------------
# Sending corrections
# ---------------------------------------------------------------------------

def push_items(item_codes, price=True, stock=True, source="Dashboard"):
    """Send ERPNext's current price and/or stock of these items to the store. Only fields
    that differ are sent. Returns one result per item: {item_code, ok, message}."""
    comparison = Comparison()
    results, simple, variations, changes = [], [], {}, {}
    for code in item_codes:
        row = comparison.row_for(code)
        reason = push_blocker(row)
        if reason:
            results.append({"item_code": code, "ok": False, "message": reason})
            continue
        update, text = {}, []
        if price and set(row["issues"]) & set(PRICE_ISSUES):
            update["regular_price"] = "{0}".format(flt(row["erp_price"]))
            text.append("price {0} -> {1}".format(row["store_price"], row["erp_price"]))
        if stock and set(row["issues"]) & set(STOCK_ISSUES):
            update.update({"manage_stock": True, "stock_quantity": row["erp_qty"]})
            text.append("stock {0} -> {1}".format(row["store_qty"] if row["store_qty"] is not None else "untracked", row["erp_qty"]))
        if not update:
            off = stock and "stock_sync_off" in row["issues"]
            results.append({"item_code": code, "ok": not off,
                "message": _("Stock sync is switched off for this item") if off else _("Already the same")})
            continue
        update["id"] = cint(row["product_id"])
        changes[cstr(update["id"])] = (code, ", ".join(text))
        if row["type"] == "variation":
            variations.setdefault(comparison.products[row["product_id"]].parent_id, []).append(update)
        else:
            simple.append(update)

    batches = [("products/batch", simple)] if simple else []
    batches += [("products/{0}/variations/batch".format(parent), updates) for parent, updates in variations.items()]
    lines = []
    for path, updates in batches:
        for product_id, error in send_batch(path, updates).items():
            code, text = changes[product_id]
            results.append({"item_code": code, "ok": not error, "message": error or text})
            lines.append("{0} (store id {1}): {2}{3}".format(code, product_id, text, " | FAILED: " + error if error else ""))
    if lines:
        write_log(source, lines, failed=any(" | FAILED: " in l for l in lines))
    return results


def push_blocker(row):
    if not row or row["kind"] != "linked":
        return _("Not linked to a store product")
    if row["disabled"]:
        return _("The item is disabled in ERPNext")
    if "broken_link" in row["issues"]:
        return _("The store product no longer exists")
    if "duplicate_link" in row["issues"]:
        return _("Another item is linked to the same store product; fix the link first")
    if row["template"] or row["type"] == "variable":
        return _("Price and stock sit on its variants")
    return None


def send_batch(path, updates):
    """{product id: error or None}; successful answers also refresh the saved copy."""
    outcome = {cstr(u["id"]): _("No answer for this product") for u in updates}
    client = get_client(timeout=100)
    for start in range(0, len(updates), PER_PAGE):
        chunk = updates[start:start + PER_PAGE]
        try:
            body = store_request("post", path, {"update": chunk}, client=client)[0]
        except StoreError as e:
            outcome.update({cstr(u["id"]): cstr(e) for u in chunk})
            continue
        for answer in body.get("update") or []:
            product_id, error = cstr(answer.get("id")), answer.get("error")
            if product_id not in outcome:
                continue
            outcome[product_id] = cstr(error.get("message") or error.get("code")) if error else None
            if not error:
                save_product(answer)
        frappe.db.commit()
    return outcome


def write_log(title, lines, failed=False, method="dashboard"):
    """Every change made from the dashboard leaves a woocommerce Log row (owner = who)."""
    make_woocommerce_log(title="{0}: {1}".format(title, lines[0] if len(lines) == 1 else _("{0} changes").format(len(lines))),
        status="Warning" if failed else "Success", method=method, message="\n".join(lines))
