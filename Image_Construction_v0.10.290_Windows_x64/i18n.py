"""UI-only translations. Stored project values and machine-readable messages stay English."""
import json
import re
import textwrap
import unicodedata
from functools import lru_cache
from pathlib import Path
import bpy

_DATA = json.loads(Path(__file__).with_name('translations.json').read_text(encoding='utf-8'))
_ALIASES = {'zh_CN': 'zh_HANS', 'zh_TW': 'zh_HANT', 'zh_Hant': 'zh_HANT', 'zh_Hans': 'zh_HANS', 'fr': 'fr_FR', 'ja': 'ja_JP', 'es_ES': 'es'}
_KEY = __package__ + '.translations'
_registered = False
_PATTERNS = []
for _source in sorted(_DATA['es'], key=lambda s: len(re.sub(r'\{\d+\}', '', s)), reverse=True):
    if not re.search(r'\{\d+\}', _source): continue
    _parts = re.split(r'(\{\d+\})', _source)
    _ids = []
    _pattern = ''
    for _part in _parts:
        if re.fullmatch(r'\{\d+\}', _part):
            _ids.append(int(_part[1:-1])); _pattern += '(.*?)'
        else: _pattern += re.escape(_part)
    _PATTERNS.append((re.compile(_pattern, re.DOTALL), _source, _ids))

def _language():
    try:
        view = bpy.context.preferences.view
        if not view.use_translate_interface: return None
        language = view.language
        if language == 'DEFAULT': language = bpy.app.translations.locale
        language = _ALIASES.get(language, language)
        return language if language in _DATA else None
    except (AttributeError, RuntimeError):
        return None

@lru_cache(maxsize=1024)
def _translate(text, language):
    table = _DATA[language]
    if text in table: return table[text]
    for pattern, source, ids in _PATTERNS:
        match = pattern.fullmatch(text)
        if match:
            values = {str(i): value for i, value in zip(ids, match.groups())}
            if source in ('Image {0}', 'Marker {0}') and not values['0'].isdigit():
                continue
            # Only these templates contain UI labels rather than user names.
            if source == '{0} All Markers ({1})':
                values['0'] = table.get(values['0'], values['0'])
            return re.sub(r'\{(\d+)\}', lambda m: values[m[1]], table[source])
    # Preserve spacing, punctuation and uppercase panel headings.
    stripped = text.strip()
    if stripped != text and stripped in table:
        return text[:len(text)-len(text.lstrip())] + table[stripped] + text[len(text.rstrip()):]
    if text.endswith(':') and text[:-1] in table: return table[text[:-1]] + ':'
    if text.isupper():
        for source, value in table.items():
            if source.upper() == text: return value.upper()
    if '\n' in text: return '\n'.join(_translate(p, language) for p in text.split('\n'))
    return text

def iface(text):
    if not isinstance(text, str) or not text: return text
    language = _language()
    return _translate(text, language) if language else text

def panel_title(title, width):
    # Long translated mode names can make Blender allocate no space to a custom
    # header label. Keep the product name readable in narrow sidebars.
    cells = sum(2 if unicodedata.east_asian_width(c) in ('W', 'F') else 1 for c in title)
    if cells * 6.4 > max(100, width - 36):
        language = _language()
        mode = _DATA.get(language, {}).get('Perspective Match', 'Perspective Match')
        return 'Image Construction (P.Match)' if '(' + mode + ')' in title else 'Image Construction'
    return title

def wrap_text(text, width):
    """Wrap translated text using approximate display cells, including CJK."""
    text = iface(text)
    for paragraph in text.splitlines():
        if not paragraph:
            yield ''
        elif not any(unicodedata.east_asian_width(c) in ('W', 'F') for c in paragraph):
            yield from textwrap.wrap(paragraph, width=max(20, int(width)))
        else:
            line, cells = '', 0
            for char in paragraph:
                size = 0 if unicodedata.combining(char) else 2 if unicodedata.east_asian_width(char) in ('W', 'F') else 1
                if cells + size > width and line:
                    yield line; line, cells = '', 0
                line += char; cells += size
            if line: yield line

def register():
    global _registered
    if _registered: return
    dictionaries = {}
    for language, table in _DATA.items():
        # RNA labels/tooltips use Blender's default and operator contexts.
        dictionaries[language] = {(context, source): value for context in ('*', 'Operator') for source, value in table.items()}
    for alias, language in _ALIASES.items(): dictionaries[alias] = dictionaries[language]
    bpy.app.translations.register(_KEY, dictionaries)
    _registered = True

def unregister():
    global _registered
    if _registered:
        bpy.app.translations.unregister(_KEY)
        _registered = False


def solve_progress(text):
    """Translate composed solver status on the UI thread, preserving raw progress."""
    language = _language()
    if not language or not isinstance(text, str): return text
    # These prefixes are added by the bounded/progressive solver, outside the
    # stage message. Parse only their numeric grammar, never user filenames.
    prefix = re.match(r'^(\d+s / \d+s · (?:[\d.eE+\-]+ px · )?)(.*)$', text, re.DOTALL)
    clock, detail = prefix.groups() if prefix else ('', text)
    attempt = re.match(r'^Attempt (\d+): (.*)$', detail, re.DOTALL)
    if attempt:
        count, detail = attempt.groups()
        label = _DATA[language]['Attempt {0}: '].format(count)
    else:
        label = ''
    if detail.startswith('Starting pair rejected: '):
        detail = _DATA[language]['Starting pair rejected: '] + iface(detail[len('Starting pair rejected: '):])
    else:
        detail = iface(detail)
    return clock + label + detail
