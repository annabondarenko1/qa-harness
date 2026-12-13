"""Functional guest shopping checks using the current smartphone listing."""

import json
import sys
from decimal import Decimal

import requests

import cart
import test_smartphone_cart as shop


REPORT = cart.ROOT / 'evidence' / 'phone-shopping.json'
PLAN = (
    ('empty', None, {}),
    ('add-A-catalog-price', ('add', 'A'), {'A': 1}),
    ('add-B-catalog-price', ('add', 'B'), {'A': 1, 'B': 1}),
    ('return-from-catalog', None, {'A': 1, 'B': 1}),
    ('remove-B', ('delete', 'B'), {'A': 1}),
    ('re-add-B', ('add', 'B'), {'A': 1, 'B': 1}),
    ('refresh-cart', None, {'A': 1, 'B': 1}),
    ('remove-A', ('delete', 'A'), {'B': 1}),
    ('remove-last-B', ('delete', 'B'), {}),
)


def catalog_price(catalog, product):
    button = catalog.select_one(
        f'article.product-vertical .quick-add-product-to-cart[data-product-id="{product["id"]}"]')
    price = button.find_parent('article').select_one('.product-vertical__price .product-price')
    shop.need(price is not None, 'missing_catalog_price')
    raw = ''.join(price.find_all(string=True, recursive=False)).strip()
    shop.need(shop.MONEY_TEXT.fullmatch(raw), 'ambiguous_catalog_price')
    return raw.translate(shop.NUMBER_SEPARATORS)


def expected_state(quantities, products):
    rows = []
    subtotal = Decimal(0)
    for alias, qty in quantities.items():
        product = products[alias]
        price = Decimal(product['price'])
        subtotal += price * qty
        rows.append({'id': product['id'], 'qty': qty, 'price': str(price),
                     'sum': str(price * qty)})
    return {'rows': rows, 'count': sum(quantities.values()),
            'subtotal': str(subtotal), 'empty': not quantities}


def check_catalog_header(session, report, count):
    report['stage'] = 'catalog-header-after-navigation'
    listing = shop.get_page(session, cart.PHONE_CATEGORY)
    if listing.select_one('.header-cart__icon a') is None:
        raise shop.ScenarioError('missing_catalog_header_counter')
    actual = int(shop.numeric_text(listing, '.header-cart__icon a', shop.COUNT_TEXT))
    result = 'PASS' if actual == count else 'MISMATCH'
    report['steps'].append({'action': report['stage'], 'result': result,
                            'expected': {'count': count}, 'actual': {'count': actual}})
    print(f"{report['stage']}: {result} count={actual} expected={count}", flush=True)


def run(session, report):
    catalog = shop.get_page(session, cart.PHONE_CATEGORY, retries=shop.FIRST_GET_RETRIES)
    products = report['products'] = shop.select_products(catalog)
    for product in products.values():
        product['price'] = catalog_price(catalog, product)
    token = shop.value(catalog, '[name=YUPE_TOKEN]')
    public_ids = {product['id'] for product in products.values()}
    positions = {}
    for action, operation, quantities in PLAN:
        if action == 'return-from-catalog':
            check_catalog_header(session, report, sum(quantities.values()))
        report['stage'] = action
        if operation:
            shop.mutate(session, operation, products, positions, token)
        actual, positions = shop.observe(shop.get_page(session, 'cart'), action, public_ids)
        step = {'action': action, 'expected': expected_state(quantities, products),
                'actual': actual, 'result': 'PASS'}
        report['steps'].append(step)
        try:
            cart.check({'when': action, 'invariants': {'items': quantities}}, actual, products)
        except ValueError as exc:
            step['result'] = 'MISMATCH'
            step['rule'] = str(exc).split()[0]
        print(f"{action}: {step['result']} count={actual['count']} subtotal={actual['subtotal']}",
              flush=True)


def main():
    report = {'started': shop.utc_now(), 'catalog': cart.PHONE_CATALOG_URL, 'stage': 'catalog',
              'products': {}, 'steps': [], 'completed': False}
    try:
        with requests.Session() as session:
            session.trust_env = False
            run(session, report)
        report['completed'] = True
    except shop.ScenarioError as exc:
        report['blocker'] = str(exc)
    except requests.RequestException:
        report['blocker'] = 'request_error'
    except (KeyError, AttributeError) as exc:
        report['blocker'] = 'unexpected_cart_or_catalog_structure_' + type(exc).__name__
    mismatches = [s['action'] for s in report['steps'] if s['result'] == 'MISMATCH']
    if mismatches:
        result = 'MISMATCH'
    elif report['completed']:
        result = 'PASS'
    else:
        result = 'BLOCKED'
    report.update(finished=shop.utc_now(), result=result, mismatches=mismatches)
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    print(result, report.get('blocker', ''), 'evidence/phone-shopping.json')
    return {'PASS': 0, 'MISMATCH': 1, 'BLOCKED': 2}[result]


if __name__ == '__main__':
    sys.exit(main())
