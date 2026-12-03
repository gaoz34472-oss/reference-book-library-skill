"""Unified retrieval, with joint selected scoring and explicit broad-store ordering."""
from contextlib import ExitStack,closing
import json
from pathlib import Path

from document_books import active_cache,cache_home,pages as book_pages
from evidence_chunks import units
from paper_bm25 import make_clauses
from document_terms import expand
from paper_search_index import cache_path,connect_read,result_item,search_cache,validate_cache
from retrieval_rank import TABLES,insert_unit,memory_index,rank


def raw_pages(catalog,record):
    if record['collection']=='legacy_books':
        return book_pages(catalog.index,record['id'])
    return json.loads(Path(record['page_text_file']).read_text(encoding='utf-8'))


def hit_identity(hit,record):
    return {**{key:value for key,value in hit.items() if key!='paper'},'document_id':record['id'],
            'kind':record['kind'],'document_type':record['document_type'],'collection':record['collection']}


def stored_hits(db,rowids,catalog,clauses):
    results=[]
    for rowid in rowids:
        info,text=db.execute('SELECT location,original FROM pages WHERE id=?',(rowid,)).fetchone()
        info=json.loads(info)
        results.append(hit_identity(result_item(info,text,clauses),catalog.get(info['paper'])))
    return results


def selected_search(catalog,records,clauses,limit,granularity,book_home=None,variant=False):
    # The existing fast cache path remains available for a scope in one store.
    collections={record['collection'] for record in records}
    if len(collections)==1 and not variant:
        collection=next(iter(collections))
        home=catalog.index
        available=cache_path(home).exists()
        if collection=='legacy_books':
            available=(cache_home(catalog.index,book_home)/'current.json').exists()
            if available:
                home=active_cache(catalog.index,book_home)
        if available:
            result=search_cache(home,clauses,[record['id'] for record in records],limit,granularity)
            return result['match_mode'],result['matched'],[
                hit_identity(hit,catalog.get(hit['paper'])) for hit in result['results']]
    # Mixed stores/uncached selections use exactly one scoring corpus.
    stored={}
    with closing(memory_index()) as db:
        for record in sorted(records,key=lambda item:item['id']):
            for unit in units(record,raw_pages(catalog,record),granularity):
                rowid=len(stored)+1; stored[rowid]=(record,unit)
                insert_unit(db,rowid,granularity,unit['text'],record['id'],unit['number'],unit['ordinal'])
        mode,count,rowids=rank(db,clauses,limit,granularity)
    return mode,count,[hit_identity(result_item(stored[rowid][1]['location'],stored[rowid][1]['text'],clauses),
                                   stored[rowid][0]) for rowid in rowids]


def broad_search(catalog,records,clauses,limit,granularity,book_home=None):
    by_store={name:[r['id'] for r in records if r['collection']==name] for name in ('legacy_books','extended')}
    with ExitStack() as stack:
        stores=[]
        for name,identifiers in by_store.items():
            if not identifiers:
                continue
            home=active_cache(catalog.index,book_home) if name=='legacy_books' else catalog.index
            if not cache_path(home).exists():
                raise ValueError('Build the full-text caches first: documents.py index')
            db=stack.enter_context(closing(connect_read(cache_path(home))))
            validate_cache(db,index=home)
            stores.append((name,identifiers,db))
        ranked=[rank(db,clauses,limit,granularity,'pages',documents=identifiers,relax=False)
                for _,identifiers,db in stores]
        if not any(count for _,count,_ in ranked):
            ranked=[rank(db,clauses,limit,granularity,'pages',documents=identifiers)
                    for _,identifiers,db in stores]
        combined=[]
        for (_,_,db),(_,_,rowids) in zip(stores,ranked):
            for position,hit in enumerate(stored_hits(db,rowids,catalog,clauses),1):
                combined.append({**hit,'collection_rank':position})
        combined.sort(key=lambda hit:(hit['collection_rank'],hit['document_id'],
                                      hit.get('pdf_page') or hit.get('content_unit'),hit['unit_id']))
        return (ranked[0][0] if ranked else 'all_groups'),sum(count for _,count,_ in ranked),combined[:limit]


def search(catalog,query,identifiers=None,*,kind=None,document_type=None,category=None,
           limit=5,granularity='page',variant=None,book_home=None):
    if not 1<=limit<=20 or granularity not in TABLES:
        raise ValueError('Use limit 1..20 and page, passage or section granularity.')
    if identifiers is not None and not 1<=len(set(identifiers))<=5:
        raise ValueError('Select one to five documents.')
    if variant and (identifiers is None or len(set(identifiers))!=1):
        raise ValueError('An alternate version requires exactly one --doc.')
    records=catalog.select(identifiers,kind,document_type,category)
    if variant and records:
        records=[catalog.get(records[0]['id'],variant)]
    terms,groups=expand(query,catalog.aliases); clauses=make_clauses(groups)
    method='selected_corpus_bm25' if identifiers is not None else 'interleaved_collection_ranks'
    mode,count,hits='unmapped_query' if not clauses else 'all_groups',0,[]
    if records and clauses:
        if identifiers is not None:
            mode,count,hits=selected_search(catalog,records,clauses,limit,granularity,book_home,bool(variant))
        else:
            mode,count,hits=broad_search(catalog,records,clauses,limit,granularity,book_home)
    return {**terms,'results':hits,'matched':count,'omitted':count-len(hits),'granularity':granularity,
            'ranking_method':method,'match_mode':mode,'complete':True,'scope_documents':len(records),
            'note':'Read source-verified evidence before citing. Broad search interleaves per-collection ranks; scores are not answer confidence.',
            'section_note':'Section search requires explicit PDF boundaries; use passage/page search if missing.' if granularity=='section' else None}
