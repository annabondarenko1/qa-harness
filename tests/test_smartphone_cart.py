"""Standalone guest-cart scenario: remove B before A."""

import hashlib
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

import cart


REPORT = cart.ROOT / 'evidence' / 'star-run.json'
TIMEOUT = 35
FIRST_GET_RETRIES = 4
PLAN = (
    ('empty', None, {}),
    ('add-A', ('add', 'A'), {'A': 1}),
    ('repeat-A', ('add', 'A'), {'A': 2}),
    ('add-B', ('add', 'B'), {'A': 2, 'B': 1}),
    ('remove-B', ('delete', 'B'), {'A': 2}),
    ('remove-A', ('delete', 'A'), {}),
)
PUBLIC_CARD = re.compile(re.escape(cart.PHONE_CATALOG_URL) + r'/[a-z0-9-]+\.html')
PUBLIC_NAME = re.compile(r'[\w .,+()/–—-]{1,200}')
INTEGER = re.compile(r'[0-9]{1,9}')
COUNT_TEXT = re.compile(r'(?:[0-9]{1,9}|[0-9]{1,3}(?P<sep>[ \u00a0\u202f])[0-9]{3}(?:(?P=sep)[0-9]{3})?)')
MONEY_TEXT = re.compile(
    r'(?:[0-9]{1,12}|[0-9]{1,3}(?P<sep>[ \u00a0\u202f])[0-9]{3}(?:(?P=sep)[0-9]{3}){0,2})'
    r'(?:[.,][0-9]{1,6})?'
)
NUMBER_SEPARATORS = str.maketrans({',': '.', ' ': None, '\u00a0': None, '\u202f': None})


class ScenarioError(Exception):
    """The only reportable errors are codes owned by this script."""


def need(condition, code):
    if not condition:
        raise ScenarioError(code)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def get_page(session, path, retries=0):
    for attempt in range(retries + 1):
        try:
            response = session.get(cart.BASE + path, timeout=TIMEOUT, allow_redirects=False)
        except (requests.ConnectionError, requests.Timeout):
            if attempt == retries:
                raise ScenarioError('get_network') from None
            time.sleep(1)
            continue
        with response:
            need(response.status_code == 200, 'get_http')
            return BeautifulSoup(response.content, 'html.parser')


def select_products(catalog):
    try:
        selected = cart.select_smartphones(catalog)
    except ValueError:
        raise ScenarioError('no_smartphone_pair') from None

    products = {}
    for alias in ('A', 'B'):
        product = selected[alias]
        name = ' '.join(product['name'].split())
        need(PUBLIC_NAME.fullmatch(name) and INTEGER.fullmatch(product['id'])
             and PUBLIC_CARD.fullmatch(product['url']), 'invalid_public_product')
        products[alias] = {'id': product['id'], 'name': name, 'url': product['url']}
    return products


def value(dom, selector):
    element = dom.select_one(selector)
    result = element.get('value') if element is not None else None
    need(isinstance(result, str) and result, 'missing_form_value')
    return result


def number(text, pattern):
    need(pattern.fullmatch(text), 'invalid_cart_number')
    return text


def numeric_text(dom, selector, pattern):
    element = dom.select_one(selector)
    need(element is not None, 'missing_cart_field')
    text = number(element.get_text().strip(), pattern)
    return text.translate(NUMBER_SEPARATORS)


def observe(dom, action, public_ids):
    rows = []
    positions = {}
    for item in dom.select('.cart-list__item'):
        pid = number(value(item, 'input[name$="[product_id]"]'), INTEGER)
        need(pid in public_ids, 'unknown_cart_product')
        positions[pid] = value(item, '.position-id')
        rows.append({
            'id': pid,
            'qty': int(number(value(item, '.position-count'), INTEGER)),
            'price': numeric_text(item, '.position-price', MONEY_TEXT),
            'sum': numeric_text(item, '.position-sum-price', MONEY_TEXT),
        })
    snapshot = {
        'action': action,
        'http': 200,
        'rows': rows,
        'count': int(numeric_text(dom, '.header-cart__icon a', COUNT_TEXT)),
        'subtotal': numeric_text(dom, '.js-cart__subtotal', MONEY_TEXT),
        'empty': any('пуст' in heading.get_text().casefold() for heading in dom.select('h1')),
    }
    return snapshot, positions


def mutate(session, operation, products, positions, token):
    route, alias = operation
    pid = products[alias]['id']
    if route == 'add':
        fields = {'Product[id]': pid}
    else:
        fields = {'id': positions[pid]}
    fields['YUPE_TOKEN'] = token
    with session.post(
        cart.BASE + 'cart/' + route, data=fields, timeout=TIMEOUT, allow_redirects=False,
        headers={'X-Requested-With': 'XMLHttpRequest', 'Referer': cart.PHONE_CATALOG_URL},
    ) as response:
        need(response.status_code == 200, 'post_http')
        try:
            result = response.json()
        except ValueError:
            raise ScenarioError('invalid_post_result') from None
        need(isinstance(result, dict) and result.get('result') is True, 'post_rejected')


def run_scenario(session, report):
    catalog = get_page(session, cart.PHONE_CATEGORY, retries=FIRST_GET_RETRIES)
    products = report['products'] = select_products(catalog)
    token = value(catalog, '[name=YUPE_TOKEN]')
    report['last_successful_step'] = 'catalog'
    public_ids = {product['id'] for product in products.values()}
    positions = {}
    for action, operation, expected in PLAN:
        report['stage'] = action
        if operation is not None:
            mutate(session, operation, products, positions, token)
        snapshot, positions = observe(get_page(session, 'cart'), action, public_ids)
        snapshot['expected_items'] = dict(expected)
        report['steps'].append(snapshot)
        for row in snapshot['rows']:
            for alias in expected:
                if row['id'] == products[alias]['id']:
                    products[alias].setdefault('price', row['price'])
        try:
            cart.check({'when': action, 'invariants': {'items': expected}}, snapshot, products)
        except ValueError:
            raise ScenarioError('cart_invariant') from None
        report['last_successful_step'] = action
        print(f"{action}: PASS, count={snapshot['count']}, subtotal={snapshot['subtotal']}")


def main():
    report = {
        'started': utc_now(),
        'site': cart.BASE,
        'catalog': cart.PHONE_CATALOG_URL,
        'sha256': None,
        'result': 'FAIL',
        'stage': 'setup',
        'failure': None,
        'last_successful_step': None,
        'products': {},
        'steps': [],
    }
    try:
        report['sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        with requests.Session() as session:
            session.trust_env = False  # No ambient netrc credentials in the guest session.
            report['stage'] = 'catalog'
            run_scenario(session, report)
        report['stage'] = 'complete'
        report['result'] = 'PASS'
    except ScenarioError as exc:
        report['failure'] = exc.args[0]
        if report['failure'] == 'no_smartphone_pair':
            report['result'] = 'BLOCKED'
    except requests.RequestException:
        report['failure'] = 'request_error'
    except KeyboardInterrupt:
        report['failure'] = 'interrupted'
    except Exception:
        # Do not echo exceptions that can embed response data or request URLs.
        report['failure'] = 'unexpected_error'

    report['finished'] = utc_now()
    last = report['last_successful_step'] or '-'
    try:
        REPORT.parent.mkdir(exist_ok=True)
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    except OSError:
        print(f'FAIL: evidence_write; last_successful_step={last}')
        return 1
    if report['result'] != 'PASS':
        print(f"{report['result']}: {report['stage']}/{report['failure']}; last_successful_step={last}")
        return 1
    print('PASS: evidence/star-run.json')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
