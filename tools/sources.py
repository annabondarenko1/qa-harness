"""Сводка по зафиксированной ревизии без скачивания всего магазина."""
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin,urlparse
rev='ba08d17f4455446e820ffeca408728e8d568b29b'
base=f'https://raw.githubusercontent.com/yupe/yupe/{rev}/'
def get(url):
    for _ in range(6):
        u=urlparse(url)
        if u.scheme!='https' or u.hostname not in ['docs.yupe.ru','brain.yupe.ru','raw.githubusercontent.com']:
            raise ValueError(url)
        r=requests.get(url,timeout=40,allow_redirects=False)
        if r.is_redirect:
            url=urljoin(url,r.headers['Location'])
            continue
        r.raise_for_status()
        return r.content.decode()
    raise ValueError('Слишком много перенаправлений')
doc=BeautifulSoup(get('https://docs.yupe.ru/'),'html.parser')
print(doc.title.get_text(strip=True))
link=doc.select_one('a[href*="nastroika-testovogo-okruzeniya"]')['href']
print(link)
print(get(urljoin('https://brain.yupe.ru/',link)+'/export/plaintext')[:470])
for path,markers in [
 ('protected/modules/cart/controllers/CartController.php',['function action','->put(','->update(','->remove(']),
 ('protected/modules/cart/components/shopping-cart/EShoppingCart.php',['function put','function getCost','function getItemsCount','+= $oldQuantity','+= $position']),
 ('themes/shop/views/cart/cart/index.php',['position-price','position-sum-price','position-count','Cart is empty'])]:
    print(base+path)
    for n,line in enumerate(get(base+path).splitlines(),1):
        if any(m in line for m in markers):
            print(n,line.strip()[:140])
