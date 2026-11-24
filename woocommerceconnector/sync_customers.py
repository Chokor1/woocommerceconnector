from __future__ import unicode_literals
import re
import frappe
from frappe import _
from frappe.utils import cstr
import requests.exceptions
from .woocommerce_requests import get_woocommerce_customers, post_request, put_request
from .utils import make_woocommerce_log, is_payment_required_error

def sync_customers():
    woocommerce_customer_list = []
    sync_woocommerce_customers(woocommerce_customer_list)
    frappe.local.form_dict.count_dict["customers"] = len(woocommerce_customer_list)

def sync_woocommerce_customers(woocommerce_customer_list):
    for woocommerce_customer in get_woocommerce_customers():
        # import new customer or update existing customer
        if not frappe.db.get_value("Customer", {"woocommerce_customer_id": woocommerce_customer.get('id')}, "name"):
            #only synch customers with address
            if woocommerce_customer.get("billing").get("address_1") != "" and woocommerce_customer.get("shipping").get("address_1") != "":
                create_customer(woocommerce_customer, woocommerce_customer_list)
            # else:
            #    make_woocommerce_log(title="customer without address", status="Error", method="create_customer",
            #        message= "customer without address found",request_data=woocommerce_customer, exception=False)
        else:
            update_customer(woocommerce_customer)

def update_customer(woocommerce_customer):
    return

# Angolan "Consumidor Final" NIF. Web customers rarely give a NIF; they are created with
# this one (it must be in FE Angola's "Skip NIF Validation For" list, as on UNICOM).
CONSUMIDOR_FINAL_NIF = "999999999"
NIF_KEY_PATTERN = re.compile(r"(^|_)(nif|vat|vat_number|tax_id|taxid|nuit)$", re.I)

def get_store_nif(*sources):
    """A NIF the store sent for this customer, if any: billing fields or meta_data keys
    such as billing_nif / _billing_nif / vat_number. Returns "" when none."""
    for source in sources:
        if not isinstance(source, dict):
            continue
        candidates = [(k, v) for k, v in source.items() if not isinstance(v, (dict, list))]
        for meta in source.get("meta_data") or []:
            if isinstance(meta, dict):
                candidates.append((cstr(meta.get("key")), meta.get("value")))
        for key, value in candidates:
            value = re.sub(r"\s+", "", cstr(value))
            if NIF_KEY_PATTERN.search(cstr(key).lstrip("_")) and len(value) >= 9:
                return value
    return ""

def find_matching_customer(email=None, customer_name=None, nif=None):
    """Existing enabled ERPNext customer for a store customer: by NIF (when the store gave
    a real one; NIFs are unique on these sites), then e-mail (customer or one of its
    contacts), then exact customer name. None when nothing matches or it is ambiguous."""
    email = cstr(email).strip()
    customer_name = cstr(customer_name).strip()
    nif = cstr(nif).strip()
    if nif and nif != CONSUMIDOR_FINAL_NIF:
        rows = frappe.db.sql("""SELECT name FROM `tabCustomer` WHERE tax_id = %s AND disabled = 0""", nif)
        if len(rows) == 1:
            return rows[0][0]
    if email:
        rows = [r[0] for r in frappe.db.sql("""
            SELECT DISTINCT dl.link_name FROM `tabContact Email` ce
            JOIN `tabDynamic Link` dl ON dl.parent = ce.parent AND dl.parenttype = 'Contact' AND dl.link_doctype = 'Customer'
            JOIN `tabCustomer` c ON c.name = dl.link_name AND c.disabled = 0
            WHERE ce.email_id = %(email)s
            UNION
            SELECT name FROM `tabCustomer` WHERE email_id = %(email)s AND disabled = 0""", {"email": email})]
        if len(rows) == 1:
            return rows[0]
        if len(rows) > 1 and customer_name:
            same_name = [r for r in rows if cstr(frappe.db.get_value("Customer", r, "customer_name")).strip().lower() == customer_name.lower()]
            if len(same_name) == 1:
                return same_name[0]
    if customer_name:
        rows = frappe.db.sql("""SELECT name FROM `tabCustomer` WHERE customer_name = %s AND disabled = 0""", customer_name)
        if len(rows) == 1:
            return rows[0][0]
    return None

def link_matching_customer(match, woocommerce_id, store_label, request_data):
    """Use an existing customer for a store customer instead of creating a duplicate.
    Stores the WooCommerce id on it when it has none yet. Returns True when linked."""
    current = frappe.db.get_value("Customer", match, "woocommerce_customer_id")
    if not current:
        frappe.db.set_value("Customer", match, "woocommerce_customer_id", cstr(woocommerce_id), update_modified=False)
        frappe.db.commit()
        make_woocommerce_log(title="Store customer {0} linked to existing customer {1}".format(store_label, match),
            status="Success", method="create_customer",
            message="Matched by e-mail or name; no new customer created.", request_data=request_data)
        return True
    make_woocommerce_log(title="Store customer {0} matches customer {1} (already linked to {2})".format(store_label, match, current),
        status="Warning", method="create_customer",
        message="No new customer created; orders of this store customer are booked on {0}.".format(match),
        request_data=request_data)
    return False

def insert_web_customer(values, store_nif):
    """Insert a Customer with the store NIF, or Consumidor Final when there is none.
    A NIF the store gave that FE Angola rejects falls back to Consumidor Final."""
    def build(tax_id):
        customer = frappe.get_doc(dict(values, doctype="Customer", tax_id=tax_id))
        customer.flags.ignore_mandatory = True
        return customer
    frappe.db.savepoint("woo_web_customer")
    try:
        return build(store_nif or CONSUMIDOR_FINAL_NIF).insert()
    except frappe.ValidationError as e:
        if not store_nif or "NIF" not in cstr(e):
            raise
        # undo only this failed insert, not the caller's work
        frappe.db.rollback(save_point="woo_web_customer")
        make_woocommerce_log(title="NIF {0} of {1} rejected, created as Consumidor Final".format(store_nif, values.get("customer_name")),
            status="Warning", method="create_customer", message=cstr(e))
        return build(CONSUMIDOR_FINAL_NIF).insert()

def create_customer(woocommerce_customer, woocommerce_customer_list):
    import frappe.utils.nestedset

    woocommerce_settings = frappe.get_doc("WooCommerce Config", "WooCommerce Config")
    
    cust_name = (woocommerce_customer.get("first_name") + " " + (woocommerce_customer.get("last_name") \
        and  woocommerce_customer.get("last_name") or "")) if woocommerce_customer.get("first_name")\
        else woocommerce_customer.get("email")
        
    try:
        # an existing customer (same e-mail or name) is reused: customer names are unique,
        # so inserting a second one failed on every sync
        store_nif = get_store_nif(woocommerce_customer, woocommerce_customer.get("billing"))
        match = find_matching_customer(woocommerce_customer.get("email") or (woocommerce_customer.get("billing") or {}).get("email"),
            cust_name, store_nif)
        if match:
            if link_matching_customer(match, woocommerce_customer.get("id"), cust_name, woocommerce_customer):
                woocommerce_customer_list.append(woocommerce_customer.get("id"))
            return

        # try to match territory
        country_name = get_country_name(woocommerce_customer["billing"]["country"])
        if frappe.db.exists("Territory", country_name):
            territory = country_name
        else:
            territory = frappe.utils.nestedset.get_root_of("Territory")
        customer = insert_web_customer({
            "name": woocommerce_customer.get("id"),
            "customer_name" : cust_name,
            "woocommerce_customer_id": woocommerce_customer.get("id"),
            "sync_with_woocommerce": 0,
            "customer_group": woocommerce_settings.customer_group,
            "territory": territory,
            "customer_type": _("Individual")
        }, store_nif)
        
        if customer:
            create_customer_address(customer, woocommerce_customer)
            create_customer_contact(customer, woocommerce_customer)
    
        woocommerce_customer_list.append(woocommerce_customer.get("id"))
        frappe.db.commit()
        make_woocommerce_log(title="create customer", status="Success", method="create_customer",
            message= "create customer",request_data=woocommerce_customer, exception=False)
            
    except Exception as e:
        if is_payment_required_error(e):
            raise e
        else:
            # e.g. the Customer is rejected by a validation (invalid NIF, duplicate name):
            # log it and carry on with the next customer
            make_woocommerce_log(title="create customer failed: {0}".format(e), status="Error", method="create_customer", message=frappe.get_traceback(),
                request_data=woocommerce_customer, exception=True)
        
def create_customer_address(customer, woocommerce_customer):
    billing_address = woocommerce_customer.get("billing")
    shipping_address = woocommerce_customer.get("shipping")
    
    if billing_address:
        country = get_country_name(billing_address.get("country"))
        if not frappe.db.exists("Country", country):
            country = "Switzerland"
        try :
            frappe.get_doc({
                "doctype": "Address",
                "woocommerce_address_id": "Billing",
                "woocommerce_company_name": billing_address.get("company") or '',
                "address_title": customer.name,
                "address_type": "Billing",
                "address_line1": billing_address.get("address_1") or "Address 1",
                "address_line2": billing_address.get("address_2"),
                "city": billing_address.get("city") or "City",
                "state": billing_address.get("state"),
                "pincode": billing_address.get("postcode"),
                "country": country,
                "phone": billing_address.get("phone"),
                "email_id": billing_address.get("email"),
                "links": [{
                    "link_doctype": "Customer",
                    "link_name": customer.name
                }],
                "woocommerce_first_name": billing_address.get("first_name"),
                "woocommerce_last_name": billing_address.get("last_name")
            }).insert()

        except Exception as e:
            make_woocommerce_log(title=e, status="Error", method="create_customer_address", message=frappe.get_traceback(),
                    request_data=woocommerce_customer, exception=True)

    if shipping_address:
        country = get_country_name(shipping_address.get("country"))
        if not frappe.db.exists("Country", country):
            country = "Switzerland"
        try :
            frappe.get_doc({
                "doctype": "Address",
                "woocommerce_address_id": "Shipping",
                "woocommerce_company_name": shipping_address.get("company") or '',
                "address_title": customer.name,
                "address_type": "Shipping",
                "address_line1": shipping_address.get("address_1") or "Address 1",
                "address_line2": shipping_address.get("address_2"),
                "city": shipping_address.get("city") or "City",
                "state": shipping_address.get("state"),
                "pincode": shipping_address.get("postcode"),
                "country": country,
                "phone": shipping_address.get("phone"),
                "email_id": shipping_address.get("email"),
                "links": [{
                    "link_doctype": "Customer",
                    "link_name": customer.name
                }],
                "woocommerce_first_name": shipping_address.get("first_name"),
                "woocommerce_last_name": shipping_address.get("last_name")
            }).insert()
            
        except Exception as e:
            make_woocommerce_log(title=e, status="Error", method="create_customer_address", message=frappe.get_traceback(),
                request_data=woocommerce_customer, exception=True)

# TODO: email and phone into child table
def create_customer_contact(customer, woocommerce_customer):
    try :
        new_contact = frappe.get_doc({
            "doctype": "Contact",
            "first_name": woocommerce_customer["billing"]["first_name"],
            "last_name": woocommerce_customer["billing"]["last_name"],
            "links": [{
                "link_doctype": "Customer",
                "link_name": customer.name
            }]
        })
        
        if woocommerce_customer["billing"]["email"]:
            new_contact.append("email_ids", {
                "email_id": woocommerce_customer["billing"]["email"],
                "is_primary": 1
            })
            
        if woocommerce_customer["billing"]["phone"]:
            new_contact.append("phone_nos", {
                "phone": woocommerce_customer["billing"]["phone"],
                "is_primary_phone": 1
            })
        new_contact.insert()

    except Exception as e:
        make_woocommerce_log(title=e, status="Error", method="create_customer_contact", message=frappe.get_traceback(),
                request_data=woocommerce_customer, exception=True)

def get_country_name(code):
    coutry_name = ''
    coutry_names = """SELECT `country_name` FROM `tabCountry` WHERE `code` = '{0}'""".format(code.lower())
    for _coutry_name in frappe.db.sql(coutry_names, as_dict=1):
        coutry_name = _coutry_name.country_name
    return coutry_name
