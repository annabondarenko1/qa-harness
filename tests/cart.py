"""Гостевая корзина Yupe. Снимки содержат только публичные данные товаров."""
import json, sys, time, hashlib
from pathlib import Path
from decimal import Decimal
from urllib.parse import urljoin
import requests, yaml
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
BASE = 'https://demo.yupe.ru/'
PHONE_CATEGORY = 'store/smartfony'
PHONE_CATALOG_URL = BASE + PHONE_CATEGORY
FILE = ROOT / 'evidence/run.json'
PLAN = [('empty', {}), ('add-A', {'A':1}), ('repeat-A', {'A':2}),
        ('update-A', {'A':3}), ('add-B', {'A':3,'B':1}),
        ('remove-A', {'B':1}), ('remove-B', {})]

def require(ok, message):
    if not ok:
        raise ValueError(message)

def is_smartphone(product):
    name = product.get('name', '')
    url = product.get('url', '')
    return (name.casefold().startswith('смартфон ') and
            url.startswith(PHONE_CATALOG_URL + '/') and url.endswith('.html'))

def select_smartphones(catalog):
    heading = catalog.select_one('h1')
    require(heading and heading.get_text(strip=True).casefold() == 'смартфоны',
            'PHONE-001: не распознан раздел «Смартфоны»')
    products = {}
    for card in catalog.select('article.product-vertical'):
        title = card.select_one('a.product-vertical__title[href]')
        button = card.select_one('.quick-add-product-to-cart[data-product-id]')
        if title is None or button is None:
            continue
        product = {'id': button['data-product-id'], 'name': title.get_text(strip=True),
                   'url': urljoin(PHONE_CATALOG_URL, title['href'])}
        if is_smartphone(product):
            products[product['id']] = product
        if len(products) == 2:
            return dict(zip('AB', products.values()))
    raise ValueError('PHONE-001: в каталоге нет двух разных смартфонов с быстрым добавлением')

def catalog_snapshot(catalog):
    cards = []
    for card in catalog.select('article.product-vertical'):
        title = card.select_one('a.product-vertical__title[href]')
        button = card.select_one('.quick-add-product-to-cart[data-product-id]')
        if title and button:
            cards.append({'id': button['data-product-id'], 'name': title.get_text(strip=True),
                          'url': urljoin(PHONE_CATALOG_URL, title['href'])})
    return {'source': PHONE_CATALOG_URL, 'heading': catalog.h1.get_text(strip=True),
            'received': time.time(), 'cards': cards}

def contracts():
    files = sorted((ROOT/'checks').glob('*.yaml'))
    require(len(files)==len(PLAN), 'Нужно семь контрактов')
    rules = (ROOT/'docs/test-rules.md').read_text(encoding='utf8')
    for i, (file, (action, state)) in enumerate(zip(files, PLAN)):
        c = yaml.safe_load(file.read_text(encoding='utf8'))
        ids = ['CART-001','COUNT-001','SUM-001'] + ([] if state else ['EMPTY-001'])
        require(c.get('catalog_path') == '/' + PHONE_CATEGORY and
                c['scenario']==f'TC-{i+1:02}' and c['when']==action and
                c['given']==(PLAN[i-1][1] if i else 'new-session') and
                c['invariants']=={'items':state,'rules':ids} and
                c['evidence']==f'evidence/run.json#/{ "steps" }/{i}' and
                all(x in rules for x in ids), f'Ошибка контракта {file.name}')
        yield c

def check(c, snap, products):
    target = c['invariants']['items']
    rows = snap['rows']
    require(snap['http']==200 and snap['action']==c['when'], 'EVID-001 шаг')
    require(len(rows)==len(target) and {r['id'] for r in rows}==
            {products[k]['id'] for k in target}, 'CART-001 состав')
    total = Decimal(0)
    for k, qty in target.items():
        row = next(r for r in rows if r['id']==products[k]['id'])
        require(row['qty']==qty, 'CART-001 количество')
        price = Decimal(row['price'])
        require(price>0 and price==Decimal(products[k]['price']) and
                price*qty==Decimal(row['sum']), 'SUM-001 строка или цена')
        total += price*qty
    require(snap['count']==sum(target.values()), 'COUNT-001 счётчик')
    require(Decimal(snap['subtotal'])==total, 'SUM-001 итог')
    require(snap['empty']==(not target), 'EMPTY-001 заголовок')

def digest():
    h=hashlib.sha256()
    for f in [Path(__file__), ROOT/'docs/test-rules.md', *sorted((ROOT/'checks').glob('*.yaml'))]:
        h.update(f.read_bytes().replace(b'\r\n',b'\n'))
    return h.hexdigest()

def verify(data, fresh=True):
    require(data['site']==BASE and data['digest']==digest(), 'EVID-001 версия')
    if fresh:
        require(0<=time.time()-data['started']<=1800, 'EVID-001 устарело')
    require(len(data['steps'])==len(PLAN), 'EVID-001 неполный прогон')
    require(len({data['products'][k]['id'] for k in 'AB'})==2,'Два разных товара')
    require(data.get('catalog') == PHONE_CATALOG_URL and
            all(is_smartphone(data['products'][k]) for k in 'AB'),
            'PHONE-001: нужны две карточки из раздела «Смартфоны»')
    listing = data['catalog_snapshot']
    require(listing['source'] == PHONE_CATALOG_URL and listing['heading'] == 'Смартфоны'
            and data['started'] <= listing['received'] <= data.get('finished', time.time())
            and all({key: product[key] for key in ('id', 'name', 'url')} in listing['cards']
                    for product in data['products'].values()), 'PHONE-001: снимок каталога')
    for c,s in zip(contracts(),data['steps']):
        check(c,s,data['products'])
    print('Проверено 7/7', 'по свежим данным' if fresh else 'по сохранённым данным')

def amount(el):
    return ''.join(el.get_text().split()).replace(',','.')

def live():
    FILE.parent.mkdir(exist_ok=True)
    FILE.unlink(missing_ok=True)
    data={'started':time.time(),'site':BASE,'catalog':PHONE_CATALOG_URL,
          'digest':digest(),'products':{},'steps':[]}
    session=requests.Session()
    def page(path):
        r=session.get(BASE+path,timeout=35,allow_redirects=False)
        require(r.status_code==200, f'GET /{path} HTTP {r.status_code}')
        return BeautifulSoup(r.content,'html.parser')
    try:
        cases=list(contracts())
        catalog=page(PHONE_CATEGORY)
        products=data['products']=select_smartphones(catalog)
        data['catalog_snapshot']=catalog_snapshot(catalog)
        for alias, product in products.items():
            print(f"{alias}: {product['name']} (ID {product['id']})", flush=True)
        token=catalog.select_one('[name=YUPE_TOKEN]')['value']
        positions={}
        for c in cases:
            action=c['when']
            if action!='empty':
                verb,k=action.split('-')
                if verb in ('add','repeat'):
                    route,fields='add',{'Product[id]':products[k]['id']}
                else:
                    route='update' if verb=='update' else 'delete'
                    fields={'id':positions[products[k]['id']]}
                    if route=='update':
                        fields['quantity']=3
                fields['YUPE_TOKEN']=token
                r=session.post(BASE+'cart/'+route,data=fields,timeout=35,allow_redirects=False,
                               headers={'X-Requested-With':'XMLHttpRequest','Referer':PHONE_CATALOG_URL})
                require(r.status_code==200 and r.json()['result'] is True, 'POST '+route+' отклонён')
            dom=page('cart')
            rows=[]
            for item in dom.select('.cart-list__item'):
                pid=item.select_one('input[name$="[product_id]"]')['value']
                positions[pid]=item.select_one('.position-id')['value']
                price=amount(item.select_one('.position-price'))
                for prod in products.values():
                    if prod['id']==pid:
                        prod.setdefault('price',price)
                rows.append(dict(id=pid,qty=int(item.select_one('.position-count')['value']),
                                 price=price,sum=amount(item.select_one('.position-sum-price'))))
            snap=dict(action=action,http=200,rows=rows,count=int(amount(dom.select_one('.header-cart__icon a'))),
                      subtotal=amount(dom.select_one('.js-cart__subtotal')),
                      empty=any('пуст' in h.get_text().lower() for h in dom.select('h1')))
            data['steps'].append(snap)
            check(c,snap,products)
            print(c['scenario'],action,'PASS',snap['count'],snap['subtotal'],flush=True)
        verify(data)
    finally:
        data['finished']=time.time()
        FILE.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
        session.close()

if __name__=='__main__':
    mode=sys.argv[1]
    if mode=='live':
        live()
    elif mode in ('gate','replay'):
        verify(json.loads((FILE if mode=='gate' else ROOT/'report/run.json').read_text(encoding='utf8')),mode=='gate')
    elif mode=='lint':
        print('Контрактов проверено:',len(list(contracts())))
    else:
        sys.exit('live | gate | replay | lint')
