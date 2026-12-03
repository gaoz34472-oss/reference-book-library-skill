"""Read-only normalization of original books and extended library records."""
import json
import hashlib
from pathlib import Path

from paper_bm25 import normalize
from document_terms import expand
from paper_evidence import document as variant_document

BOOK_TYPES={'book','book_excerpt','book_chapter'}
PAPER_TYPES={'journal_article','review_article','conference_paper','conference_abstract',
             'preprint','doctoral_thesis','master_thesis','erratum'}


def read_json(path,default):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default


def snapshot(path,default):
    if not path.exists():
        return default,None
    raw=path.read_bytes()
    return json.loads(raw),hashlib.sha256(raw).hexdigest()


def kind_of(document_type):
    return 'book' if document_type in BOOK_TYPES else 'paper' if document_type in PAPER_TYPES else 'other'


def brief(record):
    keys=('id','title','kind','document_type','categories','authors','year','version','source_format',
          'page_unit','pages','source_sha256','collection','navigation_status')
    return {key:record.get(key) for key in keys}


class Catalog:
    def __init__(self,index):
        self.index=Path(index)
        if not (self.index/'catalog.json').exists() and not (self.index/'papers.json').exists():
            raise ValueError('No library catalogs found at '+str(self.index)+'. Check the configured index path or initialize a library.')
        books,book_digest=snapshot(self.index/'catalog.json',[])
        extra=read_json(self.index/'papers.json',{'papers':[]})['papers']
        profile_data=read_json(self.index/'book-profiles.json',{'books':[]})
        profiles={item['id']:item for item in profile_data['books']}
        self.aliases=profile_data.get('aliases') or {}
        supplement,supplement_digest=snapshot(self.index/'toc-supplements.json',{})
        self.book_snapshot={'catalog.json':book_digest,'toc-supplements.json':supplement_digest}
        records=[]
        for book in books:
            card=profiles.get(book['id'],{})
            stale=bool(card and card.get('source_sha256')!=book.get('sha256'))
            if stale:
                card={}
            records.append({**book,'document_type':'book','page_unit':'pdf_page','source_format':'pdf',
                'source_sha256':book.get('sha256'),'categories':card.get('categories') or [book.get('domain','uncategorized')],
                'summary':card.get('summary',''),'curated_tags':card.get('keywords',[]),
                'contents_pdf_pages':card.get('contents_pdf_pages',[]),
                'sections':book.get('bookmarks') or supplement.get(book['id'],[]),
                'navigation_status':'profile_stale' if stale else 'unverified', 'collection':'legacy_books'})
        records.extend({**record,'collection':'extended'} for record in extra)
        if len({record['id'] for record in records})!=len(records):
            raise ValueError('Duplicate document IDs across catalogs; resolve the collision before using the unified entry.')
        self.records=[]
        for record in records:
            document_type=record.get('document_type') or 'unknown'
            self.records.append({**record,'document_type':document_type,'kind':kind_of(document_type),
                'page_unit':record.get('page_unit') or 'pdf_page',
                'source_sha256':record.get('source_sha256') or record.get('sha256'),
                'categories':record.get('categories') or []})
        self.by_id={record['id']:record for record in self.records}

    def get(self,identifier,variant=None):
        if identifier not in self.by_id:
            raise ValueError('Unknown document ID: '+identifier)
        record=self.by_id[identifier]
        if variant:
            if record['collection']=='legacy_books':
                raise ValueError('This original book has no alternate-source selector.')
            selected=variant_document(self.index,identifier,variant)
            return {**selected,'kind':record['kind'],'document_type':record['document_type'],
                    'categories':record['categories'],'collection':'extended'}
        return record

    def select(self,identifiers=None,kind=None,document_type=None,category=None):
        records=[self.get(identifier) for identifier in dict.fromkeys(identifiers)] if identifiers is not None else self.records
        return [record for record in records if (kind is None or record['kind']==kind)
                and (document_type is None or record['document_type']==document_type)
                and (category is None or category in record['categories'])]

    def find(self,query,records,stage='auto'):
        terms,groups=expand(query,self.aliases)
        if not groups:
            raise ValueError('Provide topic keywords.')
        ranked=[]
        for record in records:
            fields={'title':record['title'],
                    'keywords':' '.join((record.get('author_keywords') or [])+(record.get('curated_tags') or [])),
                    'summary':record.get('summary') or ''}
            if stage=='abstract':
                fields={'abstract':record['abstract']} if record.get('abstract') else {
                    'frontmatter_excerpt_not_abstract':record.get('screening_excerpt') or ''}
            elif stage!='auto':
                fields={stage:fields.get(stage,'')}
            scores={name:sum(any(normalize(term) in normalize(text) for term in group) for group in groups)
                    for name,text in fields.items()}
            score=sum(value*({'title':4,'keywords':3}.get(name,1)) for name,value in scores.items())
            if score:
                ranked.append((score,{**brief(record),'matched_fields':[name for name,value in scores.items() if value]}))
        ranked.sort(key=lambda item:(-item[0],item[1]['id']))
        return [item for _,item in ranked],terms

    def toc(self,record,query,limit):
        items=[{**item,'pdf_page':item.get('pdf_page',item.get('pdf_start'))
                 if record.get('page_unit')=='pdf_page' else None}
               for item in record.get('sections') or []]
        if query:
            _,groups=expand(query,self.aliases)
            ranked=[(sum(any(normalize(term) in normalize(item.get('title','')) for term in group) for group in groups),item)
                    for item in items]
            items=[item for count,item in sorted(ranked,key=lambda pair:-pair[0]) if count]
        return {'document':brief(record),'items':items[:limit],'matched':len(items),'omitted':max(0,len(items)-limit),
                'contents_pdf_pages':record.get('contents_pdf_pages') or [],
                'note':'Headings and page labels are navigation. Confirm destination pages and section extents in the source.'}
