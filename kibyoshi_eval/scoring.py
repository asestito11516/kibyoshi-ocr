"""Explicit normalization and exact Unicode-code-point Levenshtein alignment."""
import hashlib
import json
import unicodedata
from datetime import date
from array import array
from collections import Counter


def policy_digest(policy):
    return hashlib.sha256(json.dumps(policy, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def validate_policy(policy, require_approval=True):
    required = {'name', 'unicode', 'whitespace', 'replacements', 'approved_by', 'approved_on'}
    if set(policy) != required:
        raise ValueError(f'Normalization policy must contain exactly {sorted(required)}')
    if policy['unicode'] not in ('none', 'NFC', 'NFD', 'NFKC', 'NFKD'):
        raise ValueError('Unknown Unicode normalization')
    if policy['whitespace'] not in ('preserve', 'remove', 'remove_linebreaks'):
        raise ValueError('Unknown whitespace policy')
    if not isinstance(policy['replacements'], dict):
        raise ValueError('replacements must be a literal string mapping')
    for key, value in policy['replacements'].items():
        if not isinstance(key, str) or not key or not isinstance(value, str) or '\n' in key + value or '\r' in key + value:
            raise ValueError('Replacement keys must be nonempty strings; rules cannot span lines')
    if require_approval:
        if not isinstance(policy['approved_by'], str) or not policy['approved_by'].strip() or not isinstance(policy['approved_on'], str) or not policy['approved_on'].strip():
            raise ValueError('Normalization is not approved. Have the researcher set approved_by and approved_on before scoring.')
        try:
            date.fromisoformat(policy['approved_on'])
        except ValueError:
            raise ValueError('approved_on must be an ISO date (YYYY-MM-DD)') from None


def normalize(text, policy):
    """Return normalized text and original one-based source-line ownership.

    UTF-8 BOM and platform newline decoding are transport handling. No spelling,
    punctuation, kana, repetition-mark or historical-form changes are implicit.
    Literal mappings use longest match first, simultaneously, without cascading.
    """
    text = text.removeprefix('\ufeff').replace('\r\n', '\n').replace('\r', '\n')
    chars, owners = [], []
    keys = sorted(policy['replacements'], key=lambda key: (-len(key), key))
    for line_number, line in enumerate(text.split('\n'), 1):
        if line_number > 1:
            if policy['whitespace'] == 'preserve':
                chars.append('\n')
                owners.append(line_number - 1)
        if policy['unicode'] != 'none':
            line = unicodedata.normalize(policy['unicode'], line)
        i, result = 0, []
        while i < len(line):
            key = next((key for key in keys if line.startswith(key, i)), None)
            result.append(policy['replacements'][key] if key else line[i])
            i += len(key) if key else 1
        for char in ''.join(result):
            if policy['whitespace'] == 'remove' and char.isspace():
                continue
            chars.append(char)
            owners.append(line_number)
    return ''.join(chars), owners


def align(reference, hypothesis):
    """Exact alignment; ties prefer match/substitution, then deletion, insertion.

    Byte backpointers cost (N+1)*(M+1) bytes; numeric costs use two rows.
    A guard avoids accidentally exhausting memory on book-sized input.
    """
    n, m = len(reference), len(hypothesis)
    if (n + 1) * (m + 1) > 100_000_000:
        raise ValueError('Page alignment exceeds 100 million cells; split this input into pages')
    back = [bytearray(m + 1) for _ in range(n + 1)]
    back[0] = bytearray([2]) * (m + 1)
    previous = array('I', range(m + 1))
    for i, ref in enumerate(reference, 1):
        current = array('I', [i]) + array('I', [0]) * m
        back[i][0] = 1
        for j, hyp in enumerate(hypothesis, 1):
            values = (previous[j - 1] + (ref != hyp), previous[j] + 1, current[j - 1] + 1)
            direction = min(range(3), key=values.__getitem__)
            current[j] = values[direction]
            back[i][j] = direction
        previous = current
    operations, i, j = [], n, m
    while i or j:
        direction = back[i][j]
        if direction == 0:
            i, j = i - 1, j - 1
            operations.append(dict(op='equal' if reference[i] == hypothesis[j] else 'substitute', ref=reference[i], hyp=hypothesis[j], ref_pos=i, hyp_pos=j))
        elif direction == 1:
            i -= 1
            operations.append(dict(op='delete', ref=reference[i], hyp='', ref_pos=i, hyp_pos=j))
        else:
            j -= 1
            operations.append(dict(op='insert', ref='', hyp=hypothesis[j], ref_pos=i, hyp_pos=j))
    operations.reverse()
    return operations


def score(reference, hypothesis, policy):
    ref, ref_lines = normalize(reference, policy)
    hyp, hyp_lines = normalize(hypothesis, policy)
    operations = align(ref, hyp)
    for op in operations:
        # Insertions attach to the next reference character, or last at EOF.
        op['ref_line'] = ref_lines[min(op['ref_pos'], len(ref_lines) - 1)] if ref_lines else None
        op['hyp_line'] = hyp_lines[op['hyp_pos']] if op['hyp'] else None
    counts = Counter(op['op'] for op in operations)
    edits = sum(counts[k] for k in ('substitute', 'delete', 'insert'))
    return dict(reference_length=len(ref), hypothesis_length=len(hyp), edits=edits,
                substitutions=counts['substitute'], deletions=counts['delete'], insertions=counts['insert'],
                cer=edits / len(ref) if ref else None, operations=operations,
                reference=ref, hypothesis=hyp, reference_line_lengths=dict(Counter(ref_lines)))
