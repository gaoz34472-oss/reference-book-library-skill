"""Bounded navigation and evidence retrieval for individually indexed library documents."""
import argparse,json,re,unicodedata,sys
from pathlib import Path
from library_paths import INDEX
REF=INDEX
def normal(s):
    s=unicodedata.normalize('NFKC',s).casefold()
    return re.sub(r'(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])','',s)
def run(a):
    catalog=json.loads((REF/'papers.json').read_text(encoding='utf-8'))['papers']
    book=next((b for b in catalog if b['id']==a.paper),None)
    if book is None:raise ValueError('Unknown document ID')
    if getattr(a,'variant',None):
        matches=[v for v in book.get('alternate_sources',[]) if v.get('sha256','').startswith(a.variant)]
        if len(matches)!=1:raise ValueError('Variant SHA prefix must identify exactly one source')
        book={**book,**matches[0],'sections':matches[0].get('sections',[])}
    note='PDF sequences are one-based. OCR can corrupt formulas and quotations; inspect original images before citing.'
    unit=book.get('page_unit','pdf_page')
    if unit=='ebook_content_unit':note='Locations are ebook text units (at most 5000 characters), not PDF or printed pages. Cite chapter/locator and edition. '+note
    if a.command=='toc':
        items=book.get('sections',[]);terms=normal(a.query or '').split()
        if terms:
            ranked=[(sum(t in normal(x['title']) for t in terms),x) for x in items]
            items=[x for n,x in sorted(ranked,key=lambda v:-v[0]) if n]
        return {'document':book['id'],'page_unit':unit,'items':items[:a.limit],'matched':len(items),'omitted':max(0,len(items)-a.limit),'note':'Headings are navigation clues; confirm destination and section extent in the original. '+note}
    pages=json.loads(Path(book['page_text_file']).read_text(encoding='utf-8'))
    if a.command=='read':
        wanted=[]
        for part in a.pages.split(','):
            if part.isdigit():wanted.append(int(part))
            elif re.fullmatch(r'\d+-\d+',part):
                lo,hi=map(int,part.split('-'))
                if hi<lo or hi-lo>4:raise ValueError('Read at most five pages')
                wanted.extend(range(lo,hi+1))
            else:raise ValueError('Use page numbers or ranges, e.g. 12-13')
        wanted=list(dict.fromkeys(wanted))
        if not wanted or len(wanted)>5 or min(wanted)<1 or max(wanted)>len(pages):raise ValueError('Invalid page range')
        return {'document':book['id'],'source':book['source'],'readable_source':book.get('readable_source'),'page_unit':unit,'pages':[{k:p.get(k) for k in ['pdf_page','content_unit','locator','text','low_text','ocr_status','ocr_engine']} for p in pages if (p.get('pdf_page') or p.get('content_unit')) in wanted],'note':note}
    terms=normal(a.query).split()
    if not terms:raise ValueError('Provide topic keywords')
    end=a.end if a.end is not None else len(pages)
    if not 1<=a.start<=end<=len(pages):raise ValueError('Invalid search bounds')
    found=[]
    for p in pages[a.start-1:end]:
        s=normal(p['text']);hits=[s.find(t) for t in terms];count=sum(x>=0 for x in hits)
        if (count>0 if a.any else count==len(terms)):
            pos=min(x for x in hits if x>=0);start=max(0,pos-100)
            found.append((count,{'pdf_page':p.get('pdf_page'),'content_unit':p.get('content_unit'),'locator':p.get('locator'),'excerpt':s[start:start+320],'ocr_status':p.get('ocr_status'),'low_text':p['low_text']}))
    found.sort(key=lambda pair:(-pair[0],pair[1].get('pdf_page') or pair[1].get('content_unit')))
    return {'document':book['id'],'page_unit':unit,'results':[p for _,p in found[:a.limit]],'matched':len(found),'omitted':max(0,len(found)-a.limit),'note':'Snippets only locate evidence. Read full relevant pages. '+note}
def main():
    sys.stdout.reconfigure(encoding='utf-8');p=argparse.ArgumentParser(description=__doc__);s=p.add_subparsers(dest='command',required=True)
    q=s.add_parser('read');q.add_argument('--paper',required=True);q.add_argument('--pages',required=True)
    q=s.add_parser('search');q.add_argument('query');q.add_argument('--paper',required=True);q.add_argument('--start',type=int,default=1);q.add_argument('--end',type=int);q.add_argument('--any',action='store_true');q.add_argument('--limit',type=int,choices=range(1,21),default=4)
    q=s.add_parser('toc');q.add_argument('--paper',required=True);q.add_argument('--query');q.add_argument('--limit',type=int,choices=range(1,51),default=8)
    for subparser in s.choices.values():subparser.add_argument('--variant',help='Unique SHA prefix of an alternate source')
    try:print(json.dumps(run(p.parse_args()),ensure_ascii=False,separators=(',',':')));return 0
    except (ValueError,KeyError,OSError) as e:print(json.dumps({'error':str(e)},ensure_ascii=False));return 2
if __name__=='__main__':sys.exit(main())
