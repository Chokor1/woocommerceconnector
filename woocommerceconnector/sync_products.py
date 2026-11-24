from __future__ import unicode_literals
import frappe
from frappe.utils import cstr
from frappe import _
import requests.exceptions
from .exceptions import woocommerceError
from .utils import make_woocommerce_log, disable_woocommerce_sync_for_item, is_payment_required_error
from erpnext.stock.utils import get_bin
from frappe.utils import cstr, flt, cint, get_files_path
from .woocommerce_requests import post_request, get_woocommerce_items,get_woocommerce_item_variants,  put_request, get_woocommerce_item_image, get_woocommerce_categories, create_woocommerce_category, get_woocommerce_brands, create_woocommerce_brand
import base64, requests, datetime, os
from frappe.utils import get_datetime
import json

woocommerce_variants_attr_list = ["option1", "option2", "option3"]

def sync_products(price_list, warehouse, sync_from_woocommerce=False):
    woocommerce_settings = frappe.get_doc("WooCommerce Config", "WooCommerce Config")
    woocommerce_item_list = []
    if sync_from_woocommerce:
        sync_woocommerce_items(warehouse, woocommerce_item_list)
    frappe.local.form_dict.count_dict["products"] = len(woocommerce_item_list)
    if woocommerce_settings.if_not_exists_create_item_to_woocommerce == 1:
        sync_erpnext_items(price_list, warehouse, woocommerce_item_list)
    if woocommerce_settings.rewrite_stock_uom_from_wc_unit == 1:
        rewrite_stock_uom_from_wc_unit()

def sync_woocommerce_items(warehouse, woocommerce_item_list):
    return
    for woocommerce_item in get_woocommerce_items():
        try:
            make_item(warehouse, woocommerce_item, woocommerce_item_list)

        except woocommerceError as e:
            make_woocommerce_log(title="{0}".format(e), status="Error", method="sync_woocommerce_items", message=frappe.get_traceback(),
                request_data=woocommerce_item, exception=True)

        except Exception as e:
            if e.args[0] and e.args[0] == 402:
                raise e
            else:
                make_woocommerce_log(title="{0}".format(e), status="Error", method="sync_woocommerce_items", message=frappe.get_traceback(),
                    request_data=woocommerce_item, exception=True)

def make_item(warehouse, woocommerce_item, woocommerce_item_list):
    
    if has_variants(woocommerce_item):
        #replace woocommerce variants id array with actual variant info
        woocommerce_item['variants'] = get_woocommerce_item_variants(woocommerce_item.get("id"))
        
        attributes = create_attribute(woocommerce_item)
        create_item(woocommerce_item, warehouse, 1, attributes=attributes, woocommerce_item_list=woocommerce_item_list)
        create_item_variants(woocommerce_item, warehouse, attributes, woocommerce_variants_attr_list, woocommerce_item_list)

    else:
        """woocommerce_item["variant_id"] = woocommerce_item['variants'][0]["id"]"""
        attributes = create_attribute(woocommerce_item)
        create_item(woocommerce_item, warehouse, attributes=attributes, woocommerce_item_list=woocommerce_item_list)

def create_item(woocommerce_item, warehouse, has_variant=0, attributes=None, variant_of=None, woocommerce_item_list=[], template_item=None):
    woocommerce_settings = frappe.get_doc("WooCommerce Config", "WooCommerce Config")
    valuation_method = woocommerce_settings.get("valuation_method")
    weight_unit =  woocommerce_settings.get("weight_unit")
    
    item_code = get_item_code(woocommerce_item, woocommerce_settings)

    item_dict = {
        "doctype": "Item",
        "woocommerce_product_id": woocommerce_item.get("id"),
        "woocommerce_variant_id": woocommerce_item.get("id"),
        "variant_of": variant_of,
        "sync_with_woocommerce": 1,
        "is_stock_item": 1,
        "item_name": woocommerce_item.get("name"),
        "valuation_method": valuation_method,
        "description": woocommerce_item.get("description") or woocommerce_item.get("name"),
        "woocommerce_description": woocommerce_item.get("description") or woocommerce_item.get("name"),
        "woocommerce_short_description": woocommerce_item.get("short_description") or woocommerce_item.get("name"),
        "item_group": get_item_group(woocommerce_item.get("categories")),
        "has_variants": has_variant,
        "attributes": attributes or [],
        "stock_uom": get_erpnext_uom(woocommerce_item, woocommerce_settings, attributes),
        "stock_keeping_unit": woocommerce_item.get("sku"), #or get_sku(woocommerce_item),
        "default_warehouse": warehouse,
        "image": get_item_image(woocommerce_item),
        "weight_uom": weight_unit, #woocommerce_item.get("weight_unit"),
        "weight_per_unit": woocommerce_item.get("weight"),
        "web_long_description": woocommerce_item.get("description") or woocommerce_item.get("name")
        #"uoms": get_conversion_table(attributes, woocommerce_settings) if not has_variant else []
    }
    
    # in case of naming series (item_code = None), set naming series
    if not item_code:
        item_dict['naming_series'] = woocommerce_settings.item_code_naming_series
        # for variants, apply WooCommerce ID (because naming series is not applicable)
        item_dict['item_code'] = str(woocommerce_item.get("id"))
    else:
        item_dict['item_code'] = item_code
        
    if template_item:
        #variants
        item_dict["product_category"] = get_categories(template_item, is_variant=True)
    else:
        #single & templates
        item_dict["product_category"] = get_categories(woocommerce_item, is_variant=False)
            
    
    #item_dict["web_long_description"] = item_dict["woocommerce_description"]
    
    if not is_item_exists(item_dict, attributes, variant_of=variant_of, woocommerce_item_list=woocommerce_item_list):
        item_details = get_item_details(woocommerce_item)

        if not item_details:
            
            new_item = frappe.get_doc(item_dict)
            new_item.insert()
            name = new_item.name

        else:
            update_item(item_details, item_dict)
            name = item_details.name

        if not has_variant:
            add_to_price_list(woocommerce_item, name)
    
        frappe.db.commit()
        
def get_item_code(woocommerce_item, woocommerce_settings):
    item_code = ''
    if woocommerce_settings.item_code_based_on == 'WooCommerce ID':
        item_code = str(woocommerce_item.get("id"))
    elif woocommerce_settings.item_code_based_on == 'WooCommerce ID + Name':
        item_code = str(woocommerce_item.get("id")) + str(woocommerce_item.get("name"))
    elif woocommerce_settings.item_code_based_on == 'WooCommerce Name':
        item_code = str(woocommerce_item.get("name"))
    elif woocommerce_settings.item_code_based_on == 'Random Hash':
        item_code = frappe.generate_hash(length=10)
    elif woocommerce_settings.item_code_based_on == 'Naming Series':
        item_code = None
        
    return item_code
    
def get_erpnext_uom(woocommerce_item, woocommerce_settings, attributes=[]):
    if len(attributes) > 0:
        for attr in attributes:
            if attr["attribute"] == woocommerce_settings.attribute_for_uom:
                uom_match = frappe.get_all("UOM", filters={'uom_name': "{0}".format(attr["attribute_value"])}, fields=['name'])
                if len(uom_match) > 0:
                    return attr["attribute_value"]
                else:
                    frappe.log_error("{0} {1}".format(attr, woocommerce_item))
                    new_uom = frappe.get_doc({
                        'doctype': 'UOM',
                        'uom_name': attr["attribute_value"]
                    }).insert()
                    return attr["attribute_value"]
    else:
        return 'Nos'
        
#def get_conversion_table(attributes, woocommerce_settings):
#    table = []
#    conversion_value = False
#    attribute_for_uom_conversion = woocommerce_settings.attribute_for_uom_conversion or 'Nos'
#    try:
#        for attr in attributes:
#            if attr["attribute"] == attribute_for_uom_conversion:
#                conversion_value = attr["attribute_value"]
#        if conversion_value:
#            table.append({
#                "uom": woocommerce_settings.dimension_units or 'Nos',
#                "conversion_factor": int(conversion_value)
#            })
#    except Exception as e:
#        make_woocommerce_log(title="{0}".format(e), status="Error", method="get_conversion_table", message=frappe.get_traceback(),
#                    request_data=attributes, exception=True)
#    
#    return table

def create_item_variants(woocommerce_item, warehouse, attributes, woocommerce_variants_attr_list, woocommerce_item_list):
    template_item = frappe.db.get_value("Item", filters={"woocommerce_product_id": woocommerce_item.get("id")},
        fieldname=["name", "stock_uom"], as_dict=True)
    

    if template_item:
        for variant in woocommerce_item.get("variants"):
            woocommerce_item_variant = {
                "id" : variant.get("id"),
                "woocommerce_variant_id" : variant.get("id"),
                "name": woocommerce_item.get("name"),
                "item_code":  str(variant.get("id")), # + " " + woocommerce_item.get("name"),
                "title": variant.get("name"),
                "item_group": get_item_group(woocommerce_item.get("")),
                "sku": variant.get("sku"),
                "uom": template_item.stock_uom or _("Nos"),
                "item_price": variant.get("price"),
                "variant_id": variant.get("id"),
                "weight_unit": variant.get("weight_unit"),
                "net_weight": variant.get("weight")
            }

            woocommerce_variants_attr_list = variant.get("attributes")
            # create attribute list based on attribute name as key
            for variant in woocommerce_variants_attr_list:
                for attr in attributes:
                    if attr['attribute'] == variant['name']:
                        attr['attribute_value'] = get_attribute_value(variant.get("option"), variant)
                        break
            create_item(woocommerce_item_variant, warehouse, 0, attributes, 
                        variant_of=template_item.name, woocommerce_item_list=woocommerce_item_list, template_item=template_item)
                        
#add childtable with categories into items
def get_categories(woocommerce_item, is_variant=False):
    categories = []
    if not is_variant:
        try:
            for category in woocommerce_item.get("categories"):
                categories.append({'category': category.get("name")})
        except:
            pass
    else:
        try:
            erpnext_categories = frappe.db.sql("""SELECT `category` FROM `tabItem Product Category` WHERE `parent` = '{item_code}'""".format(item_code=woocommerce_item.name), as_list=True)
            for category in erpnext_categories:
                categories.append({'category': category[0]})
        except:
            pass
    return categories

#fix this
def is_item_exists(item_dict, attributes=None, variant_of=None, woocommerce_item_list=[]):
    woocommerce_item_list.append(cstr(item_dict.get("woocommerce_product_id")))

    erp_item_match = frappe.get_all("Item", 
                filters={'woocommerce_product_id': item_dict.get("woocommerce_product_id")},
                fields=['name', 'stock_uom'])
    if len(erp_item_match) > 0:
        # item does exist in ERP --> Update
        update_item(item_details=erp_item_match[0], item_dict=item_dict)
        return True

    else:
        return False

def update_item(item_details, item_dict):
    item = frappe.get_doc("Item", item_details['name'])
        
    item_dict["stock_uom"] = item_details['stock_uom']

    if not item_dict["web_long_description"]:
        del item_dict["web_long_description"]

    if item_dict.get("warehouse"):
        del item_dict["warehouse"]

    del item_dict["description"]
    del item_dict["item_code"]
    del item_dict["variant_of"]
    del item_dict["item_name"]
    if "attributes" in item_dict:
        del item_dict["attributes"]

    item.update(item_dict)
    item.flags.ignore_mandatory = True
    item.save()
                        
def has_variants(woocommerce_item):
    if len(woocommerce_item.get("variations")) >= 1:
        return True
    return False

# this function makes sure that all attributes exist in ERPNext as "Item Attribute"
def create_attribute(woocommerce_item):
    attribute = []
    # woocommerce item dict
    for attr in woocommerce_item.get('attributes'):
        if not frappe.db.get_value("Item Attribute", attr.get("name"), "name"):
            new_item_attribute_entry = frappe.get_doc({
                "doctype": "Item Attribute",
                "attribute_name": attr.get("name"),
                "woocommerce_attribute_id": attr.get("id"),
                "item_attribute_values": []
            })
            
            for attr_value in attr.get("options"):
                row = new_item_attribute_entry.append('item_attribute_values', {})
                row.attribute_value = attr_value[:140]
                row.abbr = attr_value[:140]
            
            new_item_attribute_entry.insert()
            
            if len(attr.get("options")[0]) > 140:
                attribute_value = attr.get("options")[0][:140]
            else:
                attribute_value = attr.get("options")[0]
            attribute.append({"attribute": attr.get("name"), "attribute_value": attribute_value})
        else:
            # check for attribute values
            item_attr = frappe.get_doc("Item Attribute", attr.get("name"))
            if not item_attr.numeric_values:
            # line below hinders insert of new attribute values for existing attributes
            #    if not item_attr.get("woocommerce_attribute_id"):
                    item_attr.woocommerce_attribute_id = attr.get("id")
                    old_len = len(item_attr.item_attribute_values)
                    item_attr = set_new_attribute_values(item_attr, attr.get("options"))
                    if len(item_attr.item_attribute_values) > old_len:    # only save item attributes if they have changed
                        item_attr.save()
            if len(attr.get("options")) > 0:
                if len(attr.get("options")[0]) > 140:
                    attribute_value = attr.get("options")[0][:140]
                else:
                    attribute_value = attr.get("options")[0]
            else:
                attribute_value = None
            attribute.append({"attribute": attr.get("name"), "attribute_value": attribute_value})
                #frappe.log_error(attribute.append.format(attribute.append), "append attributes")
            #else:
                #attribute.append({
                    #"attribute": attr.get("name"),
                    #"from_range": item_attr.get("from_range"),
                    #"to_range": item_attr.get("to_range"),
                    #"increment": item_attr.get("increment"),
                    #"numeric_values": item_attr.get("numeric_values")
                #})

    return attribute

def set_new_attribute_values(item_attr, values):
    for attr_value in values:
        if not any((d.abbr.lower() == attr_value[:140].lower() or d.attribute_value.lower() == attr_value[:140].lower())\
        for d in item_attr.item_attribute_values):
            item_attr.append("item_attribute_values", {
                "attribute_value": attr_value[:140],
                "abbr": attr_value[:140]
            })
    return item_attr

def get_attribute_value(variant_attr_val, attribute):
    attribute_value = frappe.db.sql("""select attribute_value from `tabItem Attribute Value`
        where parent = %s and (abbr = %s or attribute_value = %s)""", (attribute["name"], variant_attr_val,
        variant_attr_val), as_list=1)
    # check if this is really not available due to numeric value or if it is from changing attributes after creation
    if len(attribute_value) == 0 and ("{0}".format(cint(variant_attr_val)) != "{0}".format(variant_attr_val)):
        frappe.log_error("Attribute value mismatch: {attr}: {value} (potential change in attribute?".format(attr=attribute, 
            value=variant_attr_val), "WooCommerce Attribute Mismatch")
        return "{0}".format(variant_attr_val)
    return attribute_value[0][0] if len(attribute_value)>0 else cint(variant_attr_val)

def get_item_group(product_type=None):
    #woocommerce supports multiple categories per item, so we just pick a default in ERPNext
    woocommerce_settings = frappe.get_doc("WooCommerce Config", "WooCommerce Config")
    return woocommerce_settings.get("default_item_group")

def add_to_price_list(item, name):
    price_list = frappe.db.get_value("WooCommerce Config", None, "price_list")
    item_price_name = frappe.db.get_value("Item Price",
        {"item_code": name, "price_list": price_list}, "name")
    rate = item.get("sale_price") or item.get("price") or item.get("item_price") or 0
    if float(rate) > 0 and frappe.db.exists("Item", name):
        # only apply price if it is bigger than 0
        if not item_price_name:
            frappe.get_doc({
                "doctype": "Item Price",
                "price_list": price_list,
                "item_code": name,
                "price_list_rate": rate
            }).insert()
        else:
            item_rate = frappe.get_doc("Item Price", item_price_name)
            item_rate.price_list_rate = rate
            item_rate.save()


def get_item_image(woocommerce_item):
    if woocommerce_item.get("images"):
        for image in woocommerce_item.get("images"):
            if image.get("position") == 0: # the featured image
                return image
            return None
    else:
        return None

def get_item_details(woocommerce_item):
    item_details = {}

    item_details = frappe.db.get_value("Item", {"woocommerce_product_id": woocommerce_item.get("id")},
        ["name", "stock_uom", "item_name"], as_dict=1)

    if item_details:
        return item_details

    else:
        item_details = frappe.db.get_value("Item", {"woocommerce_variant_id": woocommerce_item.get("id")},
            ["name", "stock_uom", "item_name"], as_dict=1)
        return item_details

def sync_erpnext_items(price_list, warehouse, woocommerce_item_list):
    woocommerce_item_list = {}
    for item in get_woocommerce_items():
        woocommerce_item_list[int(item['id'])] = item

    for item in get_erpnext_items(price_list):
        try:
            sync_item_with_woocommerce(item, price_list, warehouse, woocommerce_item_list.get(item.get('woocommerce_product_id')))
            frappe.local.form_dict.count_dict["products"] += 1

        except woocommerceError as e:
            make_woocommerce_log(title="{0}".format(e), status="Error", method="sync_woocommerce_items", message=frappe.get_traceback(),
                request_data=item, exception=True)
        except Exception as e:
            make_woocommerce_log(title="{0}".format(e), status="Error", method="sync_woocommerce_items", message=frappe.get_traceback(),
                request_data=item, exception=True)

def get_erpnext_items(price_list):
    erpnext_items = []
    woocommerce_settings = frappe.get_doc("WooCommerce Config", "WooCommerce Config")

    last_sync_condition, item_price_condition = "", ""
    if woocommerce_settings.last_sync_datetime:
        last_sync_condition = "and modified >= '{0}' ".format(woocommerce_settings.last_sync_datetime)
        item_price_condition = "AND `tabItem Price`.`modified` >= '{0}' ".format(woocommerce_settings.last_sync_datetime)

    item_from_master = """select name, item_code, item_name, item_group,
        description, woocommerce_description, has_variants, variant_of, stock_uom, image, woocommerce_product_id,
        woocommerce_variant_id, sync_qty_with_woocommerce, weight_per_unit, weight_uom from tabItem
        where sync_with_woocommerce=1 and (variant_of is null or variant_of = '')
        and (disabled is null or disabled = 0)  %s """ % last_sync_condition

    erpnext_items.extend(frappe.db.sql(item_from_master, as_dict=1))

    template_items = [item.name for item in erpnext_items if item.has_variants]

    if len(template_items) > 0:
    #    item_price_condition += ' and i.variant_of not in (%s)'%(' ,'.join(["'%s'"]*len(template_items)))%tuple(template_items)
        # escape raw item name
        for i in range(len(template_items)):
            template_items[i] = template_items[i].replace("'", r"\'")
        # combine condition
        item_price_condition += ' AND `tabItem`.`variant_of` NOT IN (\'{0}\')'.format(
            ("' ,'".join(template_items)))
    
    item_from_item_price = """SELECT `tabItem`.`name`, 
                                     `tabItem`.`item_code`, 
                                     `tabItem`.`item_name`, 
                                     `tabItem`.`item_group`, 
                                     `tabItem`.`description`,
                                     `tabItem`.`woocommerce_description`, 
                                     `tabItem`.`has_variants`, 
                                     `tabItem`.`variant_of`, 
                                     `tabItem`.`stock_uom`, 
                                     `tabItem`.`image`, 
                                     `tabItem`.`woocommerce_product_id`,
                                     `tabItem`.`woocommerce_variant_id`, 
                                     `tabItem`.`sync_qty_with_woocommerce`, 
                                     `tabItem`.`weight_per_unit`, 
                                     `tabItem`.`weight_uom`
        FROM `tabItem`, `tabItem Price`
        WHERE `tabItem Price`.`price_list` = '%s' 
          AND `tabItem`.`name` = `tabItem Price`.`item_code`
          AND `tabItem`.`sync_with_woocommerce` = 1 
          AND (`tabItem`.`disabled` IS NULL OR `tabItem`.`disabled` = 0) %s""" %(price_list, item_price_condition)
    

    updated_price_item_list = frappe.db.sql(item_from_item_price, as_dict=1)

    # to avoid item duplication
    return [frappe._dict(tupleized) for tupleized in set(tuple(item.items())
        for item in erpnext_items + updated_price_item_list)]

def sync_item_with_woocommerce(item, price_list, warehouse, woocommerce_item=None):
    variant_item_name_list = []
    variant_list = []
    item_data = {
            "name": item.get("item_name"),
            "sku": item.get("item_code"),
            "description": item.get("woocommerce_description") or item.get("web_long_description") or item.get("description"),
            "short_description": item.get("description") or item.get("web_long_description") or item.get("woocommerce_description"),
    }
    item_data.update( get_price_and_stock_details(item, warehouse, price_list) )

    if item.get("has_variants"):  # we are dealing a variable product
        item_data["type"] = "variable"

        if item.get("variant_of"):
            item = frappe.get_doc("Item", item.get("variant_of"))

        variant_list, options, variant_item_name = get_variant_attributes(item, price_list, warehouse)
        item_data["attributes"] = options

    else:   # we are dealing with a simple product
        item_data["type"] = "simple"


    erp_item = frappe.get_doc("Item", item.get("name"))
    erp_item.flags.ignore_mandatory = True
    
    # Handle categories - get categories from Item Product Category child table
    if erp_item.product_category:
        category_ids = sync_categories_to_woocommerce(erp_item.product_category)
        if category_ids:
            item_data["categories"] = category_ids

    # Handle brand - sync brand from ERPNext to WooCommerce
    if erp_item.brand:
        brand_data = sync_brand_to_woocommerce(erp_item.brand)
        if brand_data:
            # For WooCommerce 9.4+ native brands
            if 'id' in brand_data:
                item_data["brands"] = [{"id": brand_data['id'], "name": brand_data['name']}]
            # For Perfect Brands plugin compatibility
            else:
                item_data["meta_data"] = item_data.get("meta_data", [])
                item_data["meta_data"].append({
                    "key": "pwb_brand",
                    "value": brand_data.get('slug', erp_item.brand.lower().replace(" ", "-"))
                })

    if not item.get("woocommerce_product_id"):
        item_data["status"] = "draft"

        response = create_new_item_to_woocommerce(item, item_data, erp_item, variant_item_name_list)
        if getattr(erp_item.flags, "linked_existing_sku", False) and not item.get("has_variants"):
            # an existing store product was linked instead of created: hide it if unpriced
            apply_price_visibility(erp_item.woocommerce_product_id, bool(item_data.get("regular_price")), response)

    else:
        item_data["id"] = item.get("woocommerce_product_id")
        try:
            response = put_request("products/{0}".format(item.get("woocommerce_product_id")), item_data)
            if is_duplicate_sku_error(response):
                # another store product already holds this SKU (e.g. the linked one is a
                # stray copy): move the link to the product that owns the SKU
                response = link_existing_sku_product(erp_item, response, item_data)
            if not item.get("has_variants"):
                apply_price_visibility(erp_item.woocommerce_product_id or item.get("woocommerce_product_id"),
                    bool(item_data.get("regular_price")), response)

        except requests.exceptions.HTTPError as e:
            if e.args[0] and (e.args[0].startswith("404") or e.args[0].startswith("400")):
                if frappe.db.get_value("WooCommerce Config", "WooCommerce Config", "if_not_exists_create_item_to_woocommerce"):
                    item_data["id"] = ''
                    create_new_item_to_woocommerce(item, item_data, erp_item, variant_item_name_list)
                else:
                    disable_woocommerce_sync_for_item(erp_item)
            else:
                raise e

    if variant_list:
        for variant in variant_list:
            erp_varient_item = frappe.get_doc("Item", variant["item_name"])
            if erp_varient_item.woocommerce_product_id: #varient exist in woocommerce let's update only
                r = put_request("products/{0}/variations/{1}".format(erp_item.woocommerce_product_id, erp_varient_item.woocommerce_product_id),variant)
            else:
                woocommerce_variant = post_request("products/{0}/variations".format(erp_item.woocommerce_product_id), variant)

                erp_varient_item.woocommerce_product_id = woocommerce_variant.get("id")
                erp_varient_item.woocommerce_variant_id = woocommerce_variant.get("id")
                erp_varient_item.save()

    if erp_item.image:
        try:
            item_image = get_item_image(woocommerce_item)
        except:
            item_image = None
        img_details = frappe.db.get_value("File", {"file_url": erp_item.image}, ["modified"])

        if not item_image or datetime.datetime(item_image.date_modified, '%Y-%m-%dT%H:%M:%S') < datetime.datetime(img_details[0], '%Y-%m-%d %H:%M:%S.%f'):
            sync_item_image(erp_item)

    frappe.db.commit()


def create_new_item_to_woocommerce(item, item_data, erp_item, variant_item_name_list):
    new_item = post_request("products", item_data)

    if is_duplicate_sku_error(new_item):
        # the store already has a product with this SKU: link to it instead of failing
        # (and retrying) every hour
        return link_existing_sku_product(erp_item, new_item, item_data)

    if not (isinstance(new_item, dict) and new_item.get("id")):
        # post_request returns the error body instead of raising. Saving here stored an
        # empty id (and bumped Item.modified, so the item was re-sent every hour).
        raise woocommerceError("WooCommerce did not create product for item {0}: {1}".format(
            erp_item.name, (new_item.get("message") if isinstance(new_item, dict) else None) or new_item))

    erp_item.woocommerce_product_id = new_item.get("id")

    #if not item.get("has_variants"):
        #erp_item.woocommerce_variant_id = new_item['product']["variants"][0].get("id")

    erp_item.save()
    #update_variant_item(new_item, variant_item_name_list)
    return new_item

def is_duplicate_sku_error(response):
    return isinstance(response, dict) and response.get("code") == "product_invalid_sku" \
        and bool((response.get("data") or {}).get("resource_id"))

def link_existing_sku_product(erp_item, error, item_data):
    """Link erp_item to the store product that already holds its SKU (WooCommerce gives
    its id as data.resource_id), then send the item data to that product.
    Refuses when that product is already linked to a different ERPNext item."""
    product_id = cstr((error.get("data") or {}).get("resource_id"))
    other = frappe.db.get_value("Item", {"woocommerce_product_id": product_id, "name": ("!=", erp_item.name)}, "name")
    if other:
        raise woocommerceError("SKU {0} of item {1} belongs to store product {2}, which is already linked to item {3}; fix the duplicate by hand".format(
            item_data.get("sku"), erp_item.name, product_id, other))

    previous = erp_item.woocommerce_product_id
    # db.set_value: no Item validation, which could fail for unrelated reasons
    frappe.db.set_value("Item", erp_item.name, "woocommerce_product_id", product_id)
    erp_item.woocommerce_product_id = product_id
    erp_item.flags.linked_existing_sku = True

    # never change the visibility of a live product here; the price rule decides that
    data = {k: v for k, v in item_data.items() if k not in ("id", "status")}
    response = put_request("products/{0}".format(product_id), data)
    frappe.db.commit()
    make_woocommerce_log(title="Linked item {0} to existing store product {1}".format(erp_item.name, product_id),
        status="Success", method="link_existing_sku_product",
        message="The store already had a product with SKU {0} (id {1}). Item {2} is now linked to it (was: {3}).".format(
            item_data.get("sku"), product_id, erp_item.name, previous or "not linked"))
    if isinstance(response, dict) and response.get("code"):
        raise woocommerceError("Linked item {0} to store product {1}, but updating it failed: {2}".format(
            erp_item.name, product_id, response.get("message")))
    return response

def sync_item_image(item):
    image_info = {
        "images": [{}]
    }

    if item.image:
        img_details = frappe.db.get_value("File", {"file_url": item.image}, ["file_name", "file_url", "is_private", "content_hash"])

        image_info["images"][0]["src"] = 'https://' + cstr(frappe.local.site) + img_details[1]
        image_info["images"][0]["position"] = 0

        post_request("products/{0}".format(item.woocommerce_product_id), image_info)


def validate_image_url(url):
    """ check on given url image exists or not"""
    res = requests.get(url)
    if res.headers.get("content-type") in ('image/png', 'image/jpeg', 'image/gif', 'image/bmp', 'image/tiff'):
        return True
    return False

def item_image_exists(woocommerce_product_id, image_info):
    """check same image exist or not"""
    for image in get_woocommerce_item_image(woocommerce_product_id):
        if image_info.get("image").get("filename"):
            if os.path.splitext(image.get("src"))[0].split("/")[-1] == os.path.splitext(image_info.get("image").get("filename"))[0]:
                return True
        elif image_info.get("image").get("src"):
            if os.path.splitext(image.get("src"))[0].split("/")[-1] == os.path.splitext(image_info.get("image").get("src"))[0].split("/")[-1]:
                return True
        else:
            return False

def update_variant_item(new_item, item_code_list):
    for i, name in enumerate(item_code_list):
        erp_item = frappe.get_doc("Item", name)
        erp_item.flags.ignore_mandatory = True
        erp_item.woocommerce_product_id = new_item['product']["variants"][i].get("id")
        erp_item.woocommerce_variant_id = new_item['product']["variants"][i].get("id")
        erp_item.save()

def get_variant_attributes(item, price_list, warehouse):
    options, variant_list, variant_item_name, attr_sequence = [], [], [], []
    attr_dict = {}

    for i, variant in enumerate(frappe.get_all("Item", filters={"variant_of": item.get("name")},
        fields=['name'])):

        item_variant = frappe.get_doc("Item", variant.get("name"))

        data = (get_price_and_stock_details(item_variant, warehouse, price_list))
        data["item_name"] = item_variant.name
        data["attributes"] = []
        for attr in item_variant.get('attributes'):
            attribute_option = {}
            attribute_option["name"] = attr.attribute
            attribute_option["option"] = attr.attribute_value
            data["attributes"].append(attribute_option)

            if attr.attribute not in attr_sequence:
                attr_sequence.append(attr.attribute)
            if not attr_dict.get(attr.attribute):
                attr_dict.setdefault(attr.attribute, [])

            attr_dict[attr.attribute].append(attr.attribute_value)

        variant_list.append(data)


    for i, attr in enumerate(attr_sequence):
        options.append({
            "name": attr,
            "visible": "True",
            "variation": "True",
            "position": i+1,
            "options": list(set(attr_dict[attr]))
        })
    return variant_list, options, variant_item_name

HIDDEN_NO_PRICE_META = "erp_hidden_no_price"

def get_item_website_price(item_code, price_list):
    """The selling price ERPNext itself would use today: general (no customer/supplier)
    Item Price in stock UOM, newest valid_from not in the future. Returns 0 when none."""
    rows = frappe.db.sql("""
        SELECT ip.price_list_rate
        FROM `tabItem Price` ip
        JOIN `tabItem` i ON i.name = ip.item_code
        WHERE ip.price_list = %(price_list)s AND ip.item_code = %(item_code)s
          AND IFNULL(ip.customer, '') = '' AND IFNULL(ip.supplier, '') = ''
          AND IFNULL(ip.uom, '') IN ('', i.stock_uom)
          AND (ip.valid_from IS NULL OR ip.valid_from <= CURDATE())
          AND (ip.valid_upto IS NULL OR ip.valid_upto >= CURDATE())
          AND ip.price_list_rate > 0
        ORDER BY ip.valid_from DESC, ip.modified DESC
        LIMIT 1""", {"price_list": price_list, "item_code": item_code})
    return flt(rows[0][0]) if rows else 0

def get_price_visibility_change(has_price, product):
    """What to change on a website product so it is only shown with a price.
    product is the WooCommerce product dict (status + meta_data). Returns a dict of
    fields to update, or {} when nothing has to change.
    - no price and published   -> draft, remembered with meta HIDDEN_NO_PRICE_META
    - price and hidden by us   -> published again, marker cleared
    Products someone else left in draft are never published."""
    if not isinstance(product, dict) or not product.get("id"):
        return {}
    hidden_by_us = any(m.get("key") == HIDDEN_NO_PRICE_META and cstr(m.get("value")) == "1"
        for m in (product.get("meta_data") or []))
    status = product.get("status")
    if not has_price and status == "publish":
        return {"status": "draft", "meta_data": [{"key": HIDDEN_NO_PRICE_META, "value": "1"}]}
    if has_price and hidden_by_us:
        change = {"meta_data": [{"key": HIDDEN_NO_PRICE_META, "value": "0"}]}
        if status == "draft":
            change["status"] = "publish"
        return change
    return {}

def apply_price_visibility(woocommerce_product_id, has_price, product):
    change = get_price_visibility_change(has_price, product)
    if change:
        put_request("products/{0}".format(woocommerce_product_id), change)
    return change

def get_price_and_stock_details(item, warehouse, price_list):
    actual_qty = frappe.db.get_value("Bin", {"item_code":item.get("item_code"), "warehouse": warehouse}, "actual_qty")
    reserved_qty = frappe.db.get_value("Bin", {"item_code":item.get("item_code"), "warehouse": warehouse}, "reserved_qty")
    qty = (actual_qty or 0) - (reserved_qty or 0)
    price = get_item_website_price(item.get("item_code"), price_list)

    item_price_and_quantity = {}
    if price:
        item_price_and_quantity["regular_price"] = "{0}".format(flt(price)) #only update regular price
    # without an ERPNext price we send no price at all: sending "0" wiped the website
    # price; the product is hidden instead (see apply_price_visibility)

    if item.weight_per_unit:
        if item.weight_uom and item.weight_uom.lower() in ["kg", "g", "oz", "lb", "lbs"]:
            item_price_and_quantity.update({
                "weight": "{0}".format(get_weight_in_woocommerce_unit(item.weight_per_unit, item.weight_uom))
            })

    if item.get("stock_keeping_unit"):
        # used to replace the whole dict, dropping price and stock
        item_price_and_quantity["sku"] = "{0}".format(item.stock_keeping_unit)

    if item.get("sync_qty_with_woocommerce"):
        item_price_and_quantity.update({
            "stock_quantity": "{0}".format(cint(qty) if qty else 0),
            "manage_stock": "True"
        })

    #rlavaud Do I need this???
    if item.woocommerce_variant_id:
        item_price_and_quantity["id"] = item.woocommerce_variant_id


    return item_price_and_quantity

def get_weight_in_grams(weight, weight_uom):
    convert_to_gram = {
        "kg": 1000,
        "lb": 453.592,
        "oz": 28.3495,
        "g": 1
    }

    return weight * convert_to_gram[weight_uom.lower()]

def get_weight_in_woocommerce_unit(weight, weight_uom):
    woocommerce_settings = frappe.get_doc("WooCommerce Config", "WooCommerce Config")
    weight_unit = woocommerce_settings.weight_unit
    convert_to_gram = {
        "kg": 1000,
        "lb": 453.592,
        "lbs": 453.592,
        "oz": 28.3495,
        "g": 1
    }
    convert_to_oz = {
        "kg": 0.028,
        "lb": 0.062,
        "lbs": 0.062,
        "oz": 1,
        "g": 28.349
    }
    convert_to_lb = {
        "kg": 1000,
        "lb": 1,
        "lbs": 1,
        "oz": 16,
        "g": 0.453
    }
    convert_to_kg = {
        "kg": 1,
        "lb": 2.205,
        "lbs": 2.205,
        "oz": 35.274,
        "g": 1000
    }
    if weight_unit.lower() == "g":
        return weight * convert_to_gram[weight_uom.lower()]

    if weight_unit.lower() == "oz":
        return weight * convert_to_oz[weight_uom.lower()]

    if weight_unit.lower() == "lb"  or weight_unit.lower() == "lbs":
        return weight * convert_to_lb[weight_uom.lower()]

    if weight_unit.lower() == "kg":
        return weight * convert_to_kg[weight_uom.lower()]



def trigger_update_item_stock(doc, method):
    if doc.flags.via_stock_ledger_entry:
        woocommerce_settings = frappe.get_doc("WooCommerce Config", "WooCommerce Config")
        if woocommerce_settings.woocommerce_url and woocommerce_settings.enable_woocommerce and woocommerce_settings.trigger_update_item_stock:
            update_item_stock(doc.item_code, woocommerce_settings, doc)

def update_item_stock_qty(force=False):
    woocommerce_settings = frappe.get_doc("WooCommerce Config", "WooCommerce Config")
    for item in frappe.get_all("Item", fields=["item_code"], filters={"sync_qty_with_woocommerce": '1', "disabled": ("!=", 1)}):
        try:
            update_item_stock(item.item_code, woocommerce_settings, force=force)
        except woocommerceError as e:
            make_woocommerce_log(title="{0}".format(e), status="Error", method="sync_woocommerce_items", message=frappe.get_traceback(),
                request_data=item, exception=True)

        except Exception as e:
            if is_payment_required_error(e):
                raise e
            else:
                make_woocommerce_log(title="{0}".format(e), status="Error", method="sync_woocommerce_items", message=frappe.get_traceback(),
                    request_data=item, exception=True)

def update_item_stock(item_code, woocommerce_settings, bin=None, force=False):
    item = frappe.get_doc("Item", item_code)
    if item.sync_qty_with_woocommerce:
        if not item.woocommerce_product_id:
            make_woocommerce_log(title="WooCommerce ID missing", status="Error", method="sync_woocommerce_items",
                message="Please sync WooCommerce IDs to ERP (missing for item {0})".format(item_code), request_data=item_code, exception=True)
        else:
            # removed bin date check
            # check bin creation date
            last_sync_datetime = get_datetime(woocommerce_settings.last_sync_datetime)
            bin_since_last_sync = frappe.db.sql("""SELECT COUNT(`name`) FROM `tabBin` WHERE `item_code` = '{item_code}' AND `modified` > '{last_sync_datetime}'""".format(item_code=item_code, last_sync_datetime=last_sync_datetime), as_list=True)[0][0]
            if bin_since_last_sync > 0 or force != False:
                bin = get_bin(item_code, woocommerce_settings.warehouse)

                actual_qty = bin.actual_qty
                reserved_qty = bin.reserved_qty
                qty = actual_qty - reserved_qty

                for warehouse in woocommerce_settings.warehouses:
                    _bin = get_bin(item_code, warehouse.warehouse)
                    qty += (_bin.actual_qty - _bin.reserved_qty)

				# bugfix #1582: variant control from WooCommerce, not ERPNext
				#if item.woocommerce_variant_id and int(item.woocommerce_variant_id) > 0:
					#item_data, resource = get_product_update_dict_and_resource(item.woocommerce_product_id, item.woocommerce_variant_id, is_variant=True, actual_qty=qty)
				#else:
					#item_data, resource = get_product_update_dict_and_resource(item.woocommerce_product_id, item.woocommerce_variant_id, actual_qty=qty)
                if item.woocommerce_product_id and item.variant_of:
					# item = variant
                    template_item = frappe.get_doc("Item", item.variant_of).woocommerce_product_id
                    item_data, resource = get_product_update_dict_and_resource(template_item, woocommerce_variant_id=item.woocommerce_product_id, is_variant=True, actual_qty=qty)
                else:
					# item = single
                    item_data, resource = get_product_update_dict_and_resource(item.woocommerce_product_id, actual_qty=qty)
                try:
					#make_woocommerce_log(title="Update stock of {0}".format(item.barcode), status="Started", method="update_item_stock", message="Resource: {0}, data: {1}".format(resource, item_data))
                    put_request(resource, item_data)
                except requests.exceptions.HTTPError as e:
                    if e.args[0] and e.args[0].startswith("404"):
                        make_woocommerce_log(title="{0}".format(e), status="Error", method="update_item_stock", message=frappe.get_traceback(),
                            request_data=item_data, exception=True)
                        disable_woocommerce_sync_for_item(item)
                    else:
                        raise e


def get_product_update_dict_and_resource(woocommerce_product_id, woocommerce_variant_id=None, is_variant=False, actual_qty=0):
    item_data = {}
    item_data["stock_quantity"] = "{0}".format(cint(actual_qty))
    item_data["manage_stock"] = "1"

    if is_variant:
        resource = "products/{0}/variations/{1}".format(woocommerce_product_id,woocommerce_variant_id)
    else: #simple item
        resource = "products/{0}".format(woocommerce_product_id)

    return item_data, resource

def add_w_id_to_erp():
    """Link ERPNext items to the store products with the same SKU (item_code).
    Reads every store product (any status, any modification date): the filtered list
    used before only held products changed since the last sync, so older ones were
    never linked. Only IDs are written; the sync checkboxes are left as they are."""
    woo_items = get_woocommerce_items(ignore_filter_conditions=True)
    linked, variants_linked, not_found = 0, 0, []
    for woocommerce_item in woo_items:
        sku = (woocommerce_item.get("sku") or "").strip()
        if sku:
            if frappe.db.exists("Item", sku):
                frappe.db.sql("""UPDATE `tabItem` SET `woocommerce_product_id` = %s WHERE `item_code` = %s""",
                    (cstr(woocommerce_item.get("id")), sku))
                linked += 1
            else:
                not_found.append("{0} (id {1})".format(sku, woocommerce_item.get("id")))
        if woocommerce_item.get("type") == "variable":
            for woocommerce_variant in get_woocommerce_item_variants(woocommerce_item.get("id")):
                variant_sku = (woocommerce_variant.get("sku") or "").strip()
                if variant_sku and frappe.db.exists("Item", variant_sku):
                    frappe.db.sql("""UPDATE `tabItem` SET `woocommerce_variant_id` = %s, `woocommerce_product_id` = %s
                        WHERE `item_code` = %s""", (cstr(woocommerce_variant.get("id")), cstr(woocommerce_item.get("id")), variant_sku))
                    variants_linked += 1
        frappe.db.commit()
    make_woocommerce_log(title="IDs synced: {0} products, {1} variants linked".format(linked, variants_linked),
        status="Success", method="add_w_id_to_erp",
        message="Store products read: {0}\nLinked products: {1}\nLinked variants: {2}\nStore SKUs with no ERPNext item ({3}):\n{4}".format(
            len(woo_items), linked, variants_linked, len(not_found), "\n".join(not_found)))

def rewrite_stock_uom_from_wc_unit():
    woocommerce_settings = frappe.get_doc("WooCommerce Config", "WooCommerce Config")
    sql_query = """SELECT *
        FROM (SELECT 
          `tabItem`.`item_code`, 
          `tabItem`.`stock_uom` ,
          (SELECT `tabItem Variant Attribute`.`attribute_value` 
           FROM `tabItem Variant Attribute` 
           WHERE `tabItem Variant Attribute`.`parent` = `tabItem`.`name` 
             AND `tabItem Variant Attribute`.`attribute` = "{unit}") AS `unit` 
        FROM `tabItem`
        ) AS `raw`
        WHERE 
          `raw`.`unit` IS NOT NULL
          AND `raw`.`stock_uom` != `raw`.`unit`;""".format(unit=woocommerce_settings.attribute_for_uom)
    # get all items that have different WC unit from stock_uom      
    different_unit_items = frappe.db.sql(sql_query, as_dict=True)
    # if there are items, rewrite them
    if len(different_unit_items) > 0:
        # loop through items
        for i in different_unit_items:
            item = frappe.get_doc("Item", i.item_code)
            try:
                item.stock_uom = i.unit
                item.save()
            except Exception as err:
                make_woocommerce_log(title="WC rewrite stock uom", status="Error", method="rewrite_stock_uom_from_wc_unit", 
                        message="Unabe to rewrite stock of item {0} from {1} to {2}: {3}".format(i.item_code, i.stock_uom, i.unit, err),
                        request_data=None, exception=True)
        frappe.db.commit()
    return

# this function will force load all prices
def force_load_prices(debug=False):
    # prepare all items
    if debug:
        print("Loading items (no filter conditions)...")
    items = get_woocommerce_items(ignore_filter_conditions=True)
    for item in items:
        # load prices
        load_price(item, debug)
        # check variations and also load prices
        if len(item.get('variations')) > 0:
            variants = get_woocommerce_item_variants(item.get('id'))
            for v in variants:
                load_price(v, debug)
    return

def load_price(item, debug=False):
    # find item in ERP
    erp_item_code = frappe.get_value("Item", 
        {'woocommerce_product_id': item.get('id'), 'disabled': 0}, 'name')
    if erp_item_code:
        # create or update price
        add_to_price_list(item, erp_item_code)
        if debug:
            print("Updated {0} with {1}".format(erp_item_code, item.get('price')))
    return

def sync_categories_to_woocommerce(item_categories):
    """
    Check if categories exist in WooCommerce and create them if they don't
    Returns a list of category IDs for use in product creation
    """
    if not item_categories:
        return []
    
    # Get all existing WooCommerce categories (cached for performance)
    if not hasattr(frappe.local, 'woocommerce_categories_cache'):
        try:
            wc_categories = get_woocommerce_categories()
            frappe.local.woocommerce_categories_cache = {cat['name'].lower(): cat for cat in wc_categories}
        except Exception as e:
            make_woocommerce_log(title="Error fetching WooCommerce categories", status="Error", 
                method="sync_categories_to_woocommerce", message=str(e), exception=True)
            return []
    
    category_ids = []
    
    for category_row in item_categories:
        category_name = category_row.get('category')
        if not category_name:
            continue
            
        category_name_lower = category_name.lower()
        
        # Check if category exists in cache
        if category_name_lower in frappe.local.woocommerce_categories_cache:
            category_ids.append({
                'id': frappe.local.woocommerce_categories_cache[category_name_lower]['id'],
                'name': frappe.local.woocommerce_categories_cache[category_name_lower]['name']
            })
        else:
            # Category doesn't exist, create it
            try:
                new_category = create_woocommerce_category(category_name)
                # Add to cache
                frappe.local.woocommerce_categories_cache[category_name_lower] = new_category
                category_ids.append({
                    'id': new_category['id'],
                    'name': new_category['name']
                })
                make_woocommerce_log(title="Created WooCommerce category", status="Success", 
                    method="sync_categories_to_woocommerce", 
                    message="Created category: {0} with ID: {1}".format(category_name, new_category['id']))
            except Exception as e:
                make_woocommerce_log(title="Error creating WooCommerce category", status="Error", 
                    method="sync_categories_to_woocommerce", 
                    message="Failed to create category {0}: {1}".format(category_name, str(e)), 
                    exception=True)
    
    return category_ids

def sync_brand_to_woocommerce(item_brand):
    """
    Check if brand exists in WooCommerce and create it if it doesn't
    Returns brand data for use in product creation
    """
    if not item_brand:
        return None
    
    # Get all existing WooCommerce brands (cached for performance)
    if not hasattr(frappe.local, 'woocommerce_brands_cache'):
        try:
            wc_brands = get_woocommerce_brands()
            frappe.local.woocommerce_brands_cache = {brand['name'].lower(): brand for brand in wc_brands}
        except Exception as e:
            make_woocommerce_log(title="Error fetching WooCommerce brands", status="Warning", 
                method="sync_brand_to_woocommerce", message=str(e), exception=False)
            return None
    
    brand_name_lower = item_brand.lower()
    
    # Check if brand exists in cache
    if brand_name_lower in frappe.local.woocommerce_brands_cache:
        return frappe.local.woocommerce_brands_cache[brand_name_lower]
    else:
        # Brand doesn't exist, create it
        try:
            new_brand = create_woocommerce_brand(item_brand)
            # Add to cache
            frappe.local.woocommerce_brands_cache[brand_name_lower] = new_brand
            make_woocommerce_log(title="Created WooCommerce brand", status="Success", 
                method="sync_brand_to_woocommerce", 
                message="Created brand: {0} with ID: {1}".format(item_brand, new_brand['id']))
            return new_brand
        except Exception as e:
            make_woocommerce_log(title="Error creating WooCommerce brand", status="Error", 
                method="sync_brand_to_woocommerce", 
                message="Failed to create brand {0}: {1}".format(item_brand, str(e)), 
                exception=True)
            return None