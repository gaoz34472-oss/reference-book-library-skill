"""Shared lexical normalization and source-preserving snippets."""
import re
import unicodedata


def search_text(text):
    text = unicodedata.normalize('NFKC', text).casefold()
    text = re.sub(r'([a-z])-\s*\n\s*([a-z])', r'\1\2', text).replace('\u00ad', '')
    text = re.sub(r'(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])', '', text)
    def grams(match):
        word = match.group()
        return ' '.join(word[i:i + 2] for i in range(len(word) - 1)) if len(word) > 1 else word
    return re.sub(r'[\u3400-\u9fff]+', grams, text)


def excerpt(text, clauses):
    # Preserve a map to the original text when NFKC expands ligatures or joins hyphenated lines.
    skipped = set()
    for match in re.finditer(r'(?<=[A-Za-z])-\s*\n\s*(?=[a-z])', text):
        skipped.update(range(match.start(), match.end()))
    normalized, offsets = [], []
    for index, char in enumerate(text):
        if index in skipped or char == '\u00ad':
            continue
        value = unicodedata.normalize('NFKC', char).casefold()
        normalized.append(value); offsets.extend([index] * len(value))
    normalized = ''.join(normalized)
    terms = re.findall(r'[a-z0-9]+|[\u3400-\u9fff]+', ' '.join(clauses).casefold())
    positions = [normalized.find(term) for term in terms if term not in ('and', 'or')]
    found = [position for position in positions if position >= 0]
    start = max(0, offsets[min(found)] - 100) if found else 0
    return ' '.join(text[start:start + 420].split())[:360]
