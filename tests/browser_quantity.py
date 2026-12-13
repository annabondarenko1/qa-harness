"""Use real Chromium clicks to check quantity changes in a new guest basket."""

import json
import re
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error as BrowserError, expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / 'evidence' / 'browser-quantity.json'
CATALOG = 'https://demo.yupe.ru/store/smartfony'
HEADER = '.header-cart__icon a'
ROWS = '.cart-list__item'
BUTTON = '.quick-add-product-to-cart[data-product-id]'


def now():
    return datetime.now(timezone.utc).isoformat()


def number(text):
    normalized = ''.join(text.split()).replace(',', '.')
    if not re.fullmatch(r'\d+(?:\.\d+)?', normalized):
        raise ValueError('unexpected_number_format')
    return Decimal(normalized)


def collect_products(page):
    products = []
    cards = page.locator('article.product-vertical')
    for card in cards.all():
        button = card.locator(BUTTON)
        if not button.count():
            continue
        title = card.locator('a.product-vertical__title')
        name = ' '.join(title.inner_text().split())
        pid = button.get_attribute('data-product-id')
        href = urlsplit(title.get_attribute('href'))
        if (not name.casefold().startswith('смартфон ') or not pid.isdigit()
                or not href.path.startswith('/store/smartfony/')
                or pid in [p['id'] for p in products]):
            continue
        price_text = card.locator('.product-vertical__price .product-price').evaluate(
            "el => Array.from(el.childNodes).filter(n => n.nodeType === 3).map(n => n.textContent).join('')")
        products.append({'id': pid, 'name': name, 'price': str(number(price_text))})
        if len(products) == 2:
            return products
    raise ValueError('missing_two_smartphones')


def basket(page):
    state = {'rows': {}}
    for row in page.locator(ROWS).all():
        pid = row.locator('input[name$="[product_id]"]').input_value()
        if not pid.isdigit() or pid in state['rows']:
            raise ValueError('unrecognized_or_duplicate_row')
        state['rows'][pid] = {
            'qty': int(row.locator('.position-count').input_value()),
            'unit': number(row.locator('.position-price').inner_text()),
            'line': number(row.locator('.position-sum-price').inner_text()),
        }
    state['header_count'] = int(number(page.locator(HEADER).inner_text()))
    state['cart_count'] = int(number(page.locator('#cart-total-product-count').inner_text()))
    state['subtotal'] = number(page.locator('.js-cart__subtotal').first.text_content())
    state['displayed_total'] = number(page.locator('#cart-full-cost-with-shipping').inner_text())
    return state


def expected_state(page, products, quantities):
    rows = {}
    for product, qty in zip(products, quantities):
        unit = Decimal(product['price'])
        rows[product['id']] = {'qty': qty, 'unit': unit, 'line': unit * qty}
    subtotal = sum(r['line'] for r in rows.values())
    selected = page.locator('input[name="Order[delivery_id]"]:checked')
    shipping = Decimal(0)
    if selected.count():
        fee = number(selected.get_attribute('data-price') or '0')
        threshold = number(selected.get_attribute('data-free-from') or '0')
        if selected.get_attribute('data-separate-payment') != '1' and not (threshold and subtotal >= threshold):
            shipping = fee
    return {'rows': rows, 'header_count': sum(quantities), 'cart_count': sum(quantities),
            'subtotal': subtotal, 'displayed_total': subtotal + shipping}


def exercise(page, report):
    report['stage'] = 'load_catalog'
    for attempt in range(3):
        try:
            response = page.goto(CATALOG, wait_until='domcontentloaded', timeout=25000)
            if not response or response.status != 200:
                raise ValueError('catalog_http')
            break
        except BrowserError:
            if attempt == 2:
                raise
    expect(page.locator('h1')).to_have_text('Смартфоны')
    products = report['products'] = collect_products(page)
    for index, product in enumerate(products, start=1):
        report['stage'] = 'add_via_catalog_' + product['id']
        add_button = page.locator(f'{BUTTON}[data-product-id="{product["id"]}"]')
        page.locator('article.product-vertical').filter(has=add_button).hover()
        add_button.click()
        expect(page.locator(HEADER)).to_have_text(str(index), timeout=20000)

    report['stage'] = 'open_basket'
    page.locator(HEADER).click()
    page.wait_for_url('https://demo.yupe.ru/cart', wait_until='domcontentloaded')
    expect(page.locator(ROWS)).to_have_count(2)
    # performance.timeOrigin identifies this document, including a reload at the same URL.
    origin = page.evaluate('performance.timeOrigin')
    report['cart_document_time_origin'] = origin
    navigations = []
    page.on('framenavigated', lambda frame: navigations.append(True) if frame == page.main_frame else None)
    pending = set()
    statuses = []

    def request_started(request):
        url = urlsplit(request.url)
        if url.hostname == 'demo.yupe.ru' and request.resource_type in ('xhr', 'fetch'):
            pending.add(request)

    def response_received(response):
        if response.request in pending:
            statuses.append(response.status)

    page.on('request', request_started)
    page.on('response', response_received)
    page.on('requestfinished', pending.discard)
    page.on('requestfailed', pending.discard)
    actions = [('initial', None, None, (1, 1)), ('A+', 0, 'increase', (2, 1)),
               ('B+', 1, 'increase', (2, 2)), ('A-', 0, 'decrease', (1, 2)),
               ('B-', 1, 'decrease', (1, 1))]
    for label, index, direction, quantities in actions:
        report['stage'] = label
        expected = expected_state(page, products, quantities)
        statuses.clear()
        if direction:
            pid = products[index]['id']
            row = page.locator(ROWS).filter(has=page.locator(f'input[name$="[product_id]"][value="{pid}"]'))
            row.locator('.cart-quantity-' + direction).click()
        deadline = time.monotonic() + 10
        matched_since = None
        while True:
            state = basket(page)
            same = page.evaluate('performance.timeOrigin') == origin and not navigations
            if not same:
                break
            if state == expected and not pending:
                matched_since = matched_since or time.monotonic()
                if time.monotonic() - matched_since >= 0.6:
                    break
            else:
                matched_since = None
            if time.monotonic() >= deadline:
                break
            page.wait_for_timeout(150)
        result = ('BLOCKED' if pending or any(status >= 400 for status in statuses)
                  else 'PASS' if same and state == expected else 'MISMATCH')
        report['steps'].append({'action': label, 'expected': expected, 'observed': state,
                                'same_document': same, 'xhr_statuses': list(statuses),
                                'pending_requests': len(pending), 'result': result})
        print(f'{label}: {result} cart_count={state["cart_count"]} total={state["displayed_total"]} same_document={same}', flush=True)
        if result == 'BLOCKED' or not same or (index is None and result != 'PASS'):
            return result
    return 'MISMATCH' if any(s['result'] == 'MISMATCH' for s in report['steps']) else 'PASS'


def main():
    report = {'started': now(), 'catalog': CATALOG, 'stage': 'browser_launch',
              'result': 'BLOCKED', 'steps': []}
    try:
        with sync_playwright() as pw:
            with pw.chromium.launch(channel='msedge', headless=True) as browser:
                report['browser'] = 'Microsoft Edge ' + browser.version
                context = browser.new_context(viewport={'width': 1360, 'height': 900})
                page = context.new_page()
                page.set_default_timeout(12000)
                report['result'] = exercise(page, report)
    except (BrowserError, AssertionError, ValueError) as exc:
        report['error_type'] = type(exc).__name__
        # Only record a short public diagnostic. Playwright may include dynamic DOM or URLs.
        if isinstance(exc, ValueError) and str(exc).replace('_', '').isalpha():
            report['reason'] = str(exc)
        net_error = re.search(r'net::ERR_[A-Z_]+', str(exc))
        if net_error:
            report['reason'] = net_error.group()
    finally:
        report['finished'] = now()
        REPORT.parent.mkdir(exist_ok=True)
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding='utf8')
        print(report['result'], report['stage'], REPORT.name, flush=True)
    return {'PASS': 0, 'MISMATCH': 1, 'BLOCKED': 2}[report['result']]


if __name__ == '__main__':
    raise SystemExit(main())
