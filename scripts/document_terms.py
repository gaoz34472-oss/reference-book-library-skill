"""Retain literal queries while combining paper and original-book vocabulary."""
import json
import re

from library_paths import RESOURCES
from paper_bm25 import normalize

BOOK_ALIASES={'晶格常数':'lattice parameter','位错':'dislocation','层错':'stacking fault',
    '相变':'phase transformation','扩散':'diffusion','空位':'vacancy','形核':'nucleation',
    '再结晶':'recrystallization','晶界':'grain boundary','析出':'precipitation',
    '马氏体':'martensite','孪晶':'twin'}


def expand(query,book_aliases=None):
    aliases={}
    def add(key,values):
        key=normalize(key)
        if key:
            aliases[key]=list(dict.fromkeys([*aliases.get(key,[]),*(values if isinstance(values,list) else [values])]))
    for key,value in BOOK_ALIASES.items():
        add(key,value)
    for item in json.loads((RESOURCES/'search-aliases.json').read_text(encoding='utf-8')):
        for key in item['zh']:
            add(key,item['en'])
    for key,value in (book_aliases or {}).items():
        add(key,value)
    normalized=normalize(query)
    pattern='|'.join(re.escape(key) for key in sorted(aliases,key=len,reverse=True))
    matched=list(dict.fromkeys(re.findall(pattern,normalized))) if pattern else []
    explicit=list(dict.fromkeys(re.findall(r'[a-z0-9]+',normalized)))
    groups=[tuple(dict.fromkeys([key,*aliases[key]])) for key in matched]+[(term,) for term in explicit]
    if not groups:
        groups=[(term,) for term in re.findall(r'[\u3400-\u9fff]+',normalized)]
    groups=list(dict.fromkeys(groups))
    return {'aliases':[{'zh':key,'en':aliases[key]} for key in matched],'english_keywords':explicit,
            'lookup_terms':list(dict.fromkeys(term for group in groups for term in group))},groups
