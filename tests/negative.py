"""Мутации только в памяти. Сеть не нужна."""
from copy import deepcopy
import json,time
from cart import ROOT,verify,require
def load(path):
    return json.loads((ROOT/path).read_text(encoding='utf8'))
clean=load('report/run.json')
verify(clean,False)
for path,value,rule in load('known-bad/mutations.json'):
    data=deepcopy(clean)
    offset=time.time()-data['finished']
    data['started']+=offset
    data['catalog_snapshot']['received']+=offset
    data['finished']+=offset
    node=data
    for key in path[:-1]:
        node=node[key]
    node[path[-1]]=value
    try:
        verify(data)
    except ValueError as exc:
        require(str(exc).startswith(rule),f'Неверная причина: {exc}')
        print('Отклонено',rule,path)
    else:
        raise AssertionError(f'Пропущена ошибка {path}')
