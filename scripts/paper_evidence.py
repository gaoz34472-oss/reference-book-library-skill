"""Read bounded evidence or render a PDF page after verifying the indexed source version."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

from library_paths import INDEX
from paper_search_index import load_catalog, location


def document(index, identifier, variant=None):
    records, _ = load_catalog(index)
    record = next((item for item in records if item['id'] == identifier), None)
    if record is None:
        raise ValueError('Unknown document ID.')
    if variant:
        matches = [item for item in record.get('alternate_sources', [])
                   if (item.get('sha256') or item.get('source_sha256') or '').startswith(variant)]
        if len(matches) != 1:
            raise ValueError('Variant SHA prefix must identify exactly one source.')
        selected = matches[0]
        if not selected.get('page_text_file'):
            raise ValueError('Selected variant has no independent page index.')
        if not selected.get('source'):
            raise ValueError('Selected variant has no independent source path.')
        identity = {key: record.get(key) for key in ('id', 'title', 'authors', 'year')}
        record = {**identity, **selected, 'id': identifier,
                  'source_sha256': selected.get('source_sha256') or selected.get('sha256')}
        if not record.get('page_unit'):
            pages = json.loads(Path(record['page_text_file']).read_text(encoding='utf-8'))
            if not pages:
                raise ValueError('Selected variant has an empty page index.')
            if pages[0].get('content_unit') is not None:
                record['page_unit'] = 'ebook_content_unit'
            elif pages[0].get('pdf_page') is not None:
                record['page_unit'] = 'pdf_page'
            else:
                raise ValueError('Selected variant has no unambiguous location unit.')
    return record


def verify_source(record):
    expected = record.get('source_sha256') or record.get('sha256')
    if not expected:
        raise ValueError('Source hash is unavailable; establish the source version before citing.')
    with Path(record['source']).open('rb') as stream:
        actual = hashlib.file_digest(stream, 'sha256').hexdigest()
    if actual != expected:
        raise ValueError('Source changed since indexing. Update the index and relocate evidence before citing.')
    return expected


def verified_bytes(path, expected):
    if not expected:
        raise ValueError('A source SHA-256 is required before rendering.')
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('Source changed since indexing. Update the index and relocate evidence before citing.')
    return data


def selected_units(expression):
    numbers = []
    for part in expression.split(','):
        if re.fullmatch(r'\d+', part):
            numbers.append(int(part))
        elif re.fullmatch(r'\d+-\d+', part):
            start, end = map(int, part.split('-'))
            if end < start or end - start > 4:
                raise ValueError('Read one to five source units.')
            numbers.extend(range(start, end + 1))
        else:
            raise ValueError('Use one-based page numbers or ranges, e.g. 2-3.')
    numbers = list(dict.fromkeys(numbers))
    if not numbers or len(numbers) > 5 or min(numbers) < 1:
        raise ValueError('Read one to five source units.')
    return numbers


def read_evidence(index, identifier, units, variant=None):
    record = document(index, identifier, variant)
    sha = verify_source(record)
    numbers = selected_units(units)
    pages = json.loads(Path(record['page_text_file']).read_text(encoding='utf-8'))
    key = 'content_unit' if record.get('page_unit') == 'ebook_content_unit' else 'pdf_page'
    found = {page.get(key): page for page in pages}
    if set(numbers) - set(found):
        raise ValueError('Requested source unit is not present in the index.')
    return {'document': identifier, 'title': record['title'], 'source_sha256': sha,
            'source_verified': True, 'page_unit': record.get('page_unit', 'pdf_page'),
            'pages': [{**location(record, found[number]), 'text': found[number]['text']} for number in numbers],
            'note': 'Hash verification identifies the source version; it does not verify OCR or whether the text supports a claim. '
                    'PDF labels are not verified printed page numbers. Ebook content units are not PDF pages.'}


def render_evidence(index, identifier, number, output, variant=None):
    record = document(index, identifier, variant)
    return render_record(record,number,output)


def render_record(record, number, output):
    sha = record.get('source_sha256') or record.get('sha256')
    data = verified_bytes(record['source'], sha)
    source = Path(record.get('readable_source') or record['source'])
    if record.get('page_unit', 'pdf_page') != 'pdf_page' or source.suffix.lower() != '.pdf':
        raise ValueError('Rendering requires a PDF source; ebook units are not PDF pages.')
    if str(source) != record['source']:
        expected = record.get('readable_source_sha256')
        if not expected:
            raise ValueError('The converted PDF needs its own verified readable_source_sha256 before rendering.')
        data = verified_bytes(source, expected)
    if number < 1:
        raise ValueError('PDF pages are one-based.')
    output = Path(output).resolve()
    if output == source.resolve() or output.suffix.lower() != '.png':
        raise ValueError('Choose a separate PNG output file.')
    if output.exists():
        raise ValueError('Output exists; choose a new PNG path.')
    import pypdfium2 as pdfium
    with pdfium.PdfDocument(data) as pdf:
        if number > len(pdf):
            raise ValueError('PDF page is out of range.')
        page = pdf[number - 1]
        try:
            bitmap = page.render(scale=2)
            try:
                output.parent.mkdir(parents=True, exist_ok=True)
                bitmap.to_pil().save(output)
            finally:
                bitmap.close()
        finally:
            page.close()
    return {'document': record['id'], 'pdf_page': number, 'source_sha256': sha,
            'source_verified': True, 'image': str(output)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ['read', 'verify', 'render']:
        command = sub.add_parser(name)
        command.add_argument('--paper', required=True)
        command.add_argument('--variant')
        if name == 'read':
            command.add_argument('--pages', required=True)
        elif name == 'render':
            command.add_argument('--page', type=int, required=True)
            command.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == 'read':
            result = read_evidence(INDEX, args.paper, args.pages, args.variant)
        elif args.command == 'render':
            result = render_evidence(INDEX, args.paper, args.page, args.output, args.variant)
        else:
            result = {'document': args.paper, 'source_sha256': verify_source(document(INDEX, args.paper, args.variant)),
                      'source_verified': True}
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (ValueError, OSError, KeyError, ImportError) as error:
        print(json.dumps({'error': str(error)}, ensure_ascii=False))
        return 2


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
