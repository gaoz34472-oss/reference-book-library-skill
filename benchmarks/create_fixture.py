"""Create 20 synthetic documents and 80 labeled retrieval cases without copyrighted PDFs."""
import argparse
import json
from pathlib import Path
import sys

from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from build_index import build
from paper_search_index import build_cache

# Fixed fixture topics. These are software-test documents, not scientific sources.
TOPICS = [
    ('晶界过剩体积', 'excess volume'), ('晶界能', 'grain boundary energy'),
    ('晶界迁移率', 'grain boundary mobility'), ('晶界偏析', 'grain boundary segregation'),
    ('晶粒长大', 'grain growth'), ('热膨胀系数', 'thermal expansion coefficient'),
    ('升温速率', 'heating rate'), ('起始温度', 'onset temperature'),
    ('差分膨胀法', 'difference dilatometry'), ('高压扭转', 'high pressure torsion'),
    ('分子动力学', 'molecular dynamics'), ('三晶', 'tricrystal'),
    ('三重结', 'triple junction'), ('层错能', 'stacking fault energy'),
    ('部分位错', 'partial dislocation'), ('熔化温度', 'melting temperature'),
    ('熔化潜热', 'latent heat of fusion'), ('差示扫描量热', 'differential scanning calorimetry'),
    ('高角度晶界', 'high angle grain boundary'), ('小角度晶界', 'low angle grain boundary'),
]


def create(destination):
    destination = Path(destination).resolve()
    if destination.exists():
        raise ValueError('Choose a new fixture destination; existing outputs are not overwritten.')
    pdfs = destination / 'pdfs'; pdfs.mkdir(parents=True)
    files = []
    for number, (_, english) in enumerate(TOPICS, 1):
        path = pdfs / f'study-{number:02}.pdf'
        canvas = Canvas(str(path), invariant=1)
        canvas.setTitle(f'Synthetic Study {number:02}')
        texts = [
            'Synthetic software fixture. All statements and values below are fictional.',
            f'Definition of {english}. This fixture assigns the label concept{number:02}.',
            f'Specimen{number:02} calibration condition: the fictional setting is {number * 10} kelvin.',
        ]
        for text in texts:
            canvas.drawString(40, 750, text)
            canvas.showPage()
        canvas.save()
        files.append(path)
    index = destination / 'index'
    build([], files, index, 'synthetic')
    build_cache(index)
    records = json.loads((index / 'papers.json').read_text(encoding='utf-8'))['papers']
    identifiers = {Path(record['source']).name: record['id'] for record in records}
    cases = []
    for number, (chinese, english) in enumerate(TOPICS, 1):
        identifier = identifiers[f'study-{number:02}.pdf']
        split = 'dev' if number <= 10 else 'test'
        for suffix, query, page in [('zh', chinese, 2), ('en', english, 2),
                                    ('condition', f'specimen{number:02} calibration', 3)]:
            cases.append({'id': f'{number:02}-{suffix}', 'query': query, 'split': split,
                          'answerable': True, 'scope': [identifier],
                          'gold': [{'paper': identifier, 'pdf_page': page}]})
        # Half are clearly absent; half share words but ask for unsupported information.
        query = f'unlistedphenomenon{number:02}' if number % 2 else f'{english} extraterrestrial'
        cases.append({'id': f'{number:02}-negative', 'query': query, 'split': split,
                      'answerable': False, 'scope': [identifier], 'gold': []})
    (destination / 'cases.json').write_text(json.dumps({
        'description': 'Synthetic regression fixture: 20 documents, 80 cases, document-separated dev/test. '
                       'Not a held-out real-world accuracy benchmark; alias topics overlap the shipped dictionary.',
        'cases': cases}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return {'documents': len(files), 'cases': len(cases), 'index': str(index),
            'questions': str(destination / 'cases.json')}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(create(args.output), ensure_ascii=False))
