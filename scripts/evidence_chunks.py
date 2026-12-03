"""Bounded retrieval units with exact offsets into the existing source-page text."""
import re

GRANULARITIES = ('page', 'passage', 'section')
PASSAGE_LIMIT = 1400
SECTION_LIMIT = 2800
CHUNK_VERSION = '3'


def location(record, page):
    unit = record.get('page_unit', 'pdf_page')
    return {'paper': record['id'], 'title': record['title'], 'page_unit': unit,
            'pdf_page': page.get('pdf_page') if unit == 'pdf_page' else None,
            'pdf_label': page.get('pdf_label'), 'content_unit': page.get('content_unit'),
            'locator': page.get('locator'), 'source_sha256': record.get('source_sha256') or record.get('sha256'),
            'ocr_status': page.get('ocr_status'), 'ocr_engine': page.get('ocr_engine'),
            'low_text': page.get('low_text')}


def windows(text, start, end, limit, overlap=0):
    while start < end:
        stop = min(start + limit, end)
        if stop < end:
            candidates = [m.end() + start for m in re.finditer(r'[.!?。！？](?:\s|$)|\n', text[start:stop])]
            useful = [position for position in candidates if position >= start + limit // 2]
            if useful:
                stop = useful[-1]
        yield start, stop
        if stop == end:
            break
        start = max(start + 1, stop - overlap)


def span(page, start, end, ebook):
    return {'pdf_page': None if ebook else page.get('pdf_page'),
            'content_unit': page.get('content_unit') if ebook else None,
            'locator': page.get('locator'), 'char_start': start, 'char_end': end}


def make_unit(record, page, kind, ordinal, spans, text, **metadata):
    info = location(record, page)
    number = info['pdf_page'] or info['content_unit']
    info.update(granularity=kind, unit_id=f"{record['id']}:{info['page_unit']}:{number}:{kind}:{ordinal}",
                spans=spans, evidence_pages=list(dict.fromkeys(s['pdf_page'] for s in spans if s['pdf_page'] is not None)),
                evidence_units=list(dict.fromkeys(s['content_unit'] for s in spans if s['content_unit'] is not None)),
                **metadata)
    return {'location': info, 'text': text, 'number': number, 'ordinal': ordinal}


def units(record, pages, granularity):
    if granularity not in GRANULARITIES:
        raise ValueError('Choose page, passage or section granularity.')
    ebook = record.get('page_unit') == 'ebook_content_unit'
    key = 'content_unit' if ebook else 'pdf_page'
    pages = sorted(pages, key=lambda page: page[key])
    if len({page[key] for page in pages}) != len(pages):
        raise ValueError('Duplicate source-unit numbers in page index.')
    if granularity == 'section':
        yield from sections(record, pages, ebook)
        return
    for page in pages:
        text = page.get('text') or ''
        if not text.strip():
            continue
        if granularity == 'page':
            yield make_unit(record, page, 'page', 0, [span(page, 0, len(text), ebook)], text)
            continue
        ordinal = 0
        for paragraph in re.finditer(r'\S[\s\S]*?(?=\n[ \t\r]*\n|\Z)', text):
            start, end = paragraph.span()
            while end > start and text[end - 1].isspace():
                end -= 1
            for lo, hi in windows(text, start, end, PASSAGE_LIMIT, 180):
                ordinal += 1
                yield make_unit(record, page, 'passage', ordinal, [span(page, lo, hi, ebook)], text[lo:hi])


def sections(record, pages, ebook):
    # PDF bookmarks provide page-level navigation, not inferred paragraph/heading geometry.
    if ebook or not pages:
        return
    numbers = {page['pdf_page'] for page in pages}
    headings = {}
    for entry in record.get('sections') or []:
        start = entry.get('pdf_start', entry.get('pdf_page'))
        if isinstance(start, int) and not isinstance(start, bool) and start > 0 and entry.get('title'):
            headings.setdefault(start, entry)
    starts = sorted(headings)
    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else max(numbers) + 1
        explicit_end = headings[start].get('pdf_end')
        if isinstance(explicit_end,int) and not isinstance(explicit_end,bool) and explicit_end >= start:
            end = min(end,explicit_end + 1)
        # Break long chapters into bounded windows; never fabricate a missing chapter boundary.
        selected = [page for page in pages if start <= page['pdf_page'] < end]
        chunks, current, count, ordinal = [], [], 0, 0
        for page in selected:
            text = page.get('text') or ''
            for lo, hi in windows(text, 0, len(text), SECTION_LIMIT):
                piece = text[lo:hi]
                if not piece.strip():
                    continue
                extra = len(piece) + (2 if current else 0)
                if current and (count + extra > SECTION_LIMIT or len(current) >= 5):
                    chunks.append(current); current, count = [], 0
                current.append((page, lo, hi, piece)); count += len(piece) + (2 if len(current) > 1 else 0)
        if current:
            chunks.append(current)
        for chunk in chunks:
            ordinal += 1
            first = chunk[0][0]
            yield make_unit(record, first, 'section', ordinal,
                            [span(page, lo, hi, False) for page, lo, hi, _ in chunk],
                            '\n\n'.join(piece for _, _, _, piece in chunk),
                            section_title=headings[start]['title'], section_start=start, section_end=end - 1,
                            section_boundary_source='catalog_sections', section_part=ordinal)
