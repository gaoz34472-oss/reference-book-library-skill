"""Local book retrieval. PDF sequences are one-based; PDF labels are not verified printed pages.
Search/read/verify use standard Python. Render additionally needs pypdfium2.
"""
import argparse,hashlib,json,re,sqlite3,sys,unicodedata
from pathlib import Path
from library_paths import INDEX

REF=INDEX
CATALOG=REF/'catalog.json'
CAT={b['id']:b for b in json.loads(CATALOG.read_text(encoding='utf-8'))} if CATALOG.is_file() else {}
ALIASES={'晶格常数':'lattice parameter','位错':'dislocation','层错':'stacking fault','相变':'phase transformation','扩散':'diffusion','空位':'vacancy','形核':'nucleation','再结晶':'recrystallization','晶界':'grain boundary','析出':'precipitation','马氏体':'martensite','孪晶':'twin'}

def connect():
    c=sqlite3.connect((REF/'library.sqlite3').as_uri()+'?mode=ro',uri=True);c.row_factory=sqlite3.Row;return c

def terms(q):
    q=unicodedata.normalize('NFKC',q)
    if q in ALIASES:q=ALIASES[q]
    out=[]
    for t in re.findall(r'[\u3400-\u9fff]+|[A-Za-z0-9]+',q):
        if re.fullmatch(r'[\u3400-\u9fff]+',t) and len(t)>1:out.extend(t[i:i+2] for i in range(len(t)-1))
        else:out.append(t)
    if not out:raise ValueError('Provide topic keywords.')
    return list(dict.fromkeys(out))

def brief(b):
    return {k:b[k] for k in ['id','title','source','pages','domain']}

def search(a):
    ts=terms(a.query);expr=(' OR ' if a.any else ' AND ').join('"'+t+'"' for t in ts)
    sql='SELECT p.*,bm25(search) AS rank FROM search JOIN pages p ON p.id=search.rowid WHERE search MATCH ?';params=[expr]
    selected = a.book or []
    if a.domain:
        domain_books = [book['id'] for book in CAT.values() if book['domain'] == a.domain]
        selected = [book for book in selected if book in domain_books] if selected else domain_books
        if not selected:
            return {'query':a.query,'fts_query':expr,'results':[],'note':'No indexed books in this search scope.'}
    if selected:
        sql+=' AND p.book IN ('+','.join('?' for _ in selected)+')';params+=selected
    if a.page_start is not None:
        if len(selected)!=1:raise ValueError('Page bounds require exactly one selected book.')
        end=a.page_end if a.page_end is not None else CAT[selected[0]]['pages']
        if not 1<=a.page_start<=end<=CAT[selected[0]]['pages']:raise ValueError('Invalid search page bounds.')
        sql+=' AND p.pdf_page BETWEEN ? AND ?';params.extend([a.page_start,end])
    elif a.page_end is not None:raise ValueError('--page-end requires --page-start.')
    sql+=' ORDER BY rank,p.id LIMIT ?';params.append(a.limit)
    with connect() as c:rows=[dict(r) for r in c.execute(sql,params)]
    results=[]
    for row in rows:
        text=row['search_text'];positions=[text.lower().find(t.lower()) for t in ts];positions=[i for i in positions if i>=0]
        start=max(0,min(positions,default=0)-120)
        results.append({'book':row['book'],'title':CAT[row['book']]['title'],'pdf_page':row['pdf_page'],'pdf_label_unverified':row['pdf_label'],'excerpt':text[start:start+a.excerpt_chars],'low_text':bool(row['low_text'])})
    return {'query':a.query,'fts_query':expr,'results':results,'note':'Excerpts locate evidence only. Read full pages, render formulas/tables; verify printed pages visually. If no match, try synonyms/fewer terms/--any or the book navigation.'}

def page_range(spec,maxpage):
    out=[]
    for part in spec.split(','):
        if re.fullmatch(r'\d+-\d+',part):
            lo,hi=map(int,part.split('-'))
            if hi<lo or hi-lo>=5:raise ValueError('Read at most five pages per request.')
            out.extend(range(lo,hi+1))
        elif part.isdigit():out.append(int(part))
        else:raise ValueError('Page format: 12 or 12-14 or 12,15')
    out=list(dict.fromkeys(out))
    if not out or len(out)>5 or min(out)<1 or max(out)>maxpage:raise ValueError('Invalid PDF page range.')
    return out

def read(a):
    b=CAT[a.book];wanted=page_range(a.pages,b['pages']);rows=[]
    with connect() as c:
        for p in wanted:
            row=c.execute('SELECT pdf_page,pdf_label,text,low_text,ocr_status,ocr_engine,ocr_date FROM pages WHERE book=? AND pdf_page=?',(a.book,p)).fetchone()
            if row is None:raise ValueError('Indexed page missing.')
            rows.append(dict(row))
    return {'book':brief(b),'pages':rows,'note':'pdf_label is document metadata, NOT a confirmed printed page. Text order, math and image-only regions may be incomplete. Render to verify.'}

def verify_source(b):
    p=Path(b['source'])
    if not p.is_file():raise ValueError('Source missing: '+str(p))
    with p.open('rb') as stream:
        digest=hashlib.file_digest(stream,'sha256').hexdigest()
    if digest!=b['sha256']:raise ValueError('Source changed; rebuild index before citing: '+str(p))
    return p

def render(a):
    b=CAT[a.book];page_range(str(a.page),b['pages']);p=verify_source(b)
    out=Path(a.output).expanduser().resolve()
    if out.suffix.lower()!='.png' or out.exists():raise ValueError('Choose a new .png output path.')
    import pypdfium2 as pdfium
    out.parent.mkdir(parents=True,exist_ok=True)
    d=pdfium.PdfDocument(str(p));page=d[a.page-1]
    bitmap=page.render(scale=a.size/max(page.get_width(),page.get_height()))
    bitmap.to_pil().save(out);bitmap.close();page.close();d.close()
    return {'book':a.book,'pdf_page':a.page,'image':str(out),'source':str(p)}

def verify(a):
    counts={};checked=[]
    with connect() as c:
        assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        for b in CAT.values():
            n=c.execute('SELECT count(*) FROM pages WHERE book=?',(b['id'],)).fetchone()[0]
            assert n==b['pages'],b['id'];counts[b['id']]=n
            if a.sources:verify_source(b);checked.append(b['id'])
        assert c.execute('SELECT count(*) FROM search').fetchone()[0]==sum(counts.values())
    return {'status':'ok','book_files':len(CAT),'indexed_pages':sum(counts.values()),'pages_by_file':counts,'verified_sources':checked,'extraction_errors':sum(len(b['extraction_errors']) for b in CAT.values()),'low_text_pages':sum(len(b['low_text_pages']) for b in CAT.values())}

def toc(a):
    b=CAT[a.book];items=b['bookmarks']
    if a.query:items=[i for i in items if a.query.lower() in i['title'].lower()]
    return {'book':brief(b),'bookmarks':items[:a.limit],'matched':len(items),'frontmatter_file':str(REF/f'{a.book}-frontmatter.txt'),'note':'Bookmark destinations in split PDFs may be stale. Read the destination page to confirm the heading. If missing, inspect the frontmatter and search heading words.'}

def main():
    sys.stdout.reconfigure(encoding='utf-8');sys.stderr.reconfigure(encoding='utf-8')
    p=argparse.ArgumentParser(description=__doc__);s=p.add_subparsers(dest='command',required=True)
    s.add_parser('list')
    q=s.add_parser('search');q.add_argument('query');q.add_argument('--book',choices=CAT,action='append');q.add_argument('--domain');q.add_argument('--any',action='store_true');q.add_argument('--limit',type=int,choices=range(1,31),default=4);q.add_argument('--excerpt-chars',type=int,choices=range(100,1501),default=320);q.add_argument('--page-start',type=int);q.add_argument('--page-end',type=int)
    q=s.add_parser('read');q.add_argument('--book',required=True,choices=CAT);q.add_argument('--pages',required=True)
    q=s.add_parser('render');q.add_argument('--book',required=True,choices=CAT);q.add_argument('--page',required=True,type=int);q.add_argument('--output',required=True);q.add_argument('--size',type=int,choices=range(800,4001),default=1800)
    q=s.add_parser('toc');q.add_argument('--book',required=True,choices=CAT);q.add_argument('--query');q.add_argument('--limit',type=int,choices=range(1,201),default=10)
    q=s.add_parser('verify');q.add_argument('--sources',action='store_true')
    a=p.parse_args()
    try:
        result=[brief(b) for b in CAT.values()] if a.command=='list' else {'search':search,'read':read,'render':render,'verify':verify,'toc':toc}[a.command](a)
        print(json.dumps(result,ensure_ascii=False,indent=2));return 0
    except (ValueError,OSError,sqlite3.Error,AssertionError,ImportError) as e:
        print(json.dumps({'error':str(e)},ensure_ascii=False),file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
