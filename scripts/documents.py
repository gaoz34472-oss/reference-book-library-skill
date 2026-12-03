"""One bounded, source-aware entry for books, papers and other local materials."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sqlite3
import sys

from document_catalog import Catalog,brief
from document_books import build_books_cache
from document_search import hit_identity,raw_pages,search
from evidence_chunks import location
from library_paths import INDEX
from paper_evidence import render_record,selected_units,verify_source
from paper_search_index import build_cache


def read(catalog,record,expression):
    numbers=selected_units(expression)
    sha=verify_source(record)
    key='content_unit' if record.get('page_unit')=='ebook_content_unit' else 'pdf_page'
    rows=raw_pages(catalog,record)
    if len({row.get(key) for row in rows})!=len(rows):
        raise ValueError('Duplicate source-unit numbers; repair the index.')
    indexed={row.get(key):row for row in rows}
    if set(numbers)-set(indexed):
        raise ValueError('Requested source units are missing from the index.')
    return {'document':brief(record),'source_sha256':sha,'source_verified':True,
            'page_unit':record.get('page_unit','pdf_page'),
            'pages':[{**hit_identity(location(record,indexed[n]),record),'text':indexed[n]['text']} for n in numbers],
            'note':'Source hashes identify a version. Inspect original figures/formulas; PDF labels are not verified printed pages.'}


def parser():
    root=argparse.ArgumentParser(description=__doc__)
    commands=root.add_subparsers(dest='command',required=True)
    commands.add_parser('index',help='build or refresh derived search caches without changing original catalogs')
    for name in ('list','find','search'):
        command=commands.add_parser(name)
        command.add_argument('--kind',choices=['book','paper','other'])
        command.add_argument('--type',dest='document_type',help='exact catalog document_type')
        command.add_argument('--category')
        command.add_argument('--limit',type=int,choices=range(1,21),default=5)
        if name!='list':
            command.add_argument('query')
        if name=='find':
            command.add_argument('--stage',choices=['auto','title','keywords','summary','abstract'],default='auto')
        if name=='search':
            scope=command.add_mutually_exclusive_group(required=True)
            scope.add_argument('--doc',action='append')
            scope.add_argument('--all',action='store_true')
            command.add_argument('--granularity',choices=['page','passage','section'],default='page')
            command.add_argument('--variant')
    for name in ('inspect','toc','read','verify','render'):
        command=commands.add_parser(name)
        command.add_argument('--doc',required=True)
        command.add_argument('--variant')
        if name=='toc':
            command.add_argument('--query'); command.add_argument('--limit',type=int,choices=range(1,51),default=8)
        if name=='read':
            command.add_argument('--pages',required=True,help='one to five PDF pages or ebook content units')
        if name=='render':
            command.add_argument('--page',type=int,required=True); command.add_argument('--output',type=Path,required=True)
    return root


def run(args,catalog):
    if args.command=='index':
        books=build_books_cache(catalog)
        extended=build_cache(catalog.index) if any(r['collection']=='extended' for r in catalog.records) else {'documents':0,'status':'not_needed'}
        return {'books':books,'extended':extended}
    if args.command in ('list','find','search'):
        if args.command=='search':
            return search(catalog,args.query,args.doc,kind=args.kind,document_type=args.document_type,
                          category=args.category,limit=args.limit,granularity=args.granularity,variant=args.variant)
        records=catalog.select(kind=args.kind,document_type=args.document_type,category=args.category)
        if args.command=='find':
            results,terms=catalog.find(args.query,records,args.stage)
        else:
            results,terms=[brief(r) for r in sorted(records,key=lambda r:r['id'])],{}
        return {**terms,'results':results[:args.limit],'matched':len(results),'omitted':max(0,len(results)-args.limit),
                'catalog_size':len(catalog.records),'types':dict(Counter(r['document_type'] for r in records)),
                'note':'Metadata is navigation, not evidence. Narrow by type/category or use find for title and keyword matching.'}
    record=catalog.get(args.doc,args.variant)
    if args.command=='inspect':
        return {'document':brief(record),'summary':record.get('summary'),'abstract':record.get('abstract'),
                'metadata_status':record.get('metadata_status'),'contents_pdf_pages':record.get('contents_pdf_pages') or [],
                'variants':[{'sha256':v.get('source_sha256') or v.get('sha256'),'version':v.get('version'),
                             'page_unit':v.get('page_unit'),'has_independent_index':bool(v.get('page_text_file'))}
                            for v in record.get('alternate_sources',[])],
                'note':'Check metadata status and edition. Summaries are navigation only.'}
    if args.command=='toc':
        return catalog.toc(record,args.query,args.limit)
    if args.command=='read':
        return read(catalog,record,args.pages)
    if args.command=='verify':
        return {'document':brief(record),'source_verified':True,'source_sha256':verify_source(record)}
    return {**render_record(record,args.page,args.output),'document':brief(record)}


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    args=parser().parse_args()
    try:
        print(json.dumps(run(args,Catalog(INDEX)),ensure_ascii=False))
        return 0
    except (ValueError,OSError,KeyError,TypeError,sqlite3.Error,ImportError) as error:
        print(json.dumps({'error':str(error)},ensure_ascii=False))
        return 2


if __name__=='__main__':
    sys.exit(main())
