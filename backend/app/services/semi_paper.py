"""Compare paper identity on new entries. Keep the original spelling on every voucher."""

from unicodedata import normalize


def voucher_key(value):
    # Width, case and copied whitespace carry no identity. Keep punctuation and leading zeroes.
    return ''.join(normalize('NFKC', str(value or '')).casefold().split())


def source_identity(data):
    return (
        voucher_key(data.get('source_system') or 'MANUAL'),
        voucher_key(data.get('source_no')),
        voucher_key(data.get('source_line')),
    )


def same_line(data, other):
    left, right = voucher_key(data.get('source_line')), voucher_key(other.get('source_line'))
    return (
        bool(voucher_key(other.get('source_no')))
        and voucher_key(data.get('source_no')) == voucher_key(other.get('source_no'))
        and (not left or not right or left == right)
    )


def party_identity(value, rows, snapshot=None):
    """Resolve the paper issuer, preserving any explicit processor identity."""
    text = voucher_key(value)
    if snapshot and snapshot.get('id'):
        return {snapshot['id']}, {
            text,
            voucher_key(snapshot.get('code')),
            voucher_key(snapshot.get('name')),
        } - {''}
    if not text:
        return set(), set()
    ids = {
        row['id']
        for row in rows
        if any(voucher_key(v) == text for v in (row['code'], row['name'], *row.get('aliases', [])))
    }
    return ids, {text}


def same_paper_party(left, right, rows, prior=None, current=None):
    """A missing or ambiguous label cannot prove the papers came from different parties."""
    first, names = party_identity(left, rows, prior)
    second, others = party_identity(right, rows, current)
    if first and second:
        return not first.isdisjoint(second)
    return not (names and others and names.isdisjoint(others))


def matches_handover(left, right, rows, prior=None):
    """An alias may continue an original only when it resolves to one counterparty."""
    if not (voucher_key(left) and voucher_key(right)):
        return False
    if left == right:
        return True
    first, _ = party_identity(left, rows, prior)
    second, _ = party_identity(right, rows)
    return len(first) == 1 and first == second


def distinct_receipt_parties(left, right):
    # A local handover number belongs to the party that issued it. The grouped
    # command also checks aliases against the partner register before posting.
    if not (left.get('receipt_group_id') or right.get('receipt_group_id')):
        return False
    a, b = (voucher_key(x.get('counterparty')) for x in (left, right))
    return bool(a and b and a != b)


def _defect_party(entries, data):
    source = entries.get(data.get('original_id'), {})
    # Linked returns inherit their actual handing-over party from the
    # original dispatch, independently of any typed or missing label.
    return source.get('data', {}).get('counterparty') or data.get('counterparty')


def guard_stock_paper(entries, entry, party_rows):
    """Preserve independent batch lines while rejecting a second posting of the same signed line."""
    from app.services.semi_handoffs import dependency_conflict, reversal_events

    kind, data = entry['kind'], entry['data']
    link = {'ISSUE': 'batch_id', 'RETURN': 'original_id', 'DEFECT_RETURN': 'original_id'}.get(kind)
    if not link or not voucher_key(data.get('source_no')):
        return
    standalone = kind == 'DEFECT_RETURN' and not data.get('original_id')
    if not standalone and not data.get(link):
        return
    for row in entries.values():
        old = row['data']
        if row['kind'] != kind or not same_line(old, data):
            continue
        if kind == 'DEFECT_RETURN' and (standalone or not old.get('original_id')):
            # The same proof can arrive before or after locating its dispatch.
            # Without two distinct dispatches it cannot establish a second return.
            party, prior = (_defect_party(entries, d) for d in (data, old))
            if not same_paper_party(party, prior, party_rows):
                continue
        elif old.get(link) != data[link]:
            continue
        if row.get('reversed'):
            corrections = reversal_events(entries, row)
            if corrections and all(x['business_date'] <= entry['business_date'] for x in corrections):
                continue
            dependency_conflict('重办日期不能早于原行冲销日期', [row, *corrections], entries)
        name = {'ISSUE': '该批次领料', 'RETURN': '该笔原发的退料', 'DEFECT_RETURN': '该笔不良退回'}[kind]
        hint = '凭证行已登记，请核对纸单及原行号'
        if not voucher_key(old.get('source_line')):
            hint = '凭证已登记，原记录无行号，请先核对原单'
        dependency_conflict(name + hint, [row], entries)


def delivery_groups(entries):
    """Project each original handover and the latest posting for each of its lines."""
    voided = {}
    groups = {}
    for row in entries.values():
        data = row['data']
        if row['kind'] == 'CORRECTION' and not row.get('reversed'):
            source = data.get('original_id')
            if entries.get(source, {}).get('reversed'):
                voided[source] = row['business_date']
        if row['kind'] != 'F2_DELIVERY':
            continue
        root = data.get('replaces_delivery_id') or row['id']
        group = groups.setdefault(root, dict(events=[], documents=set(), lines={}))
        group['events'].append(row['id'])
        group['documents'].update(data.get('document_ids') or [])
        for detail in data.get('lines', []):
            group['lines'][voucher_key(detail['line'])] = detail

    for group in groups.values():
        ids = group['documents']
        cleared = ids and all(i in voided for i in ids)
        group['reversed_on'] = max(voided[i] for i in ids) if cleared else ''
        group['options'] = (
            []
            if cleared
            else [
                {'id': line['id'], 'line': line['line'], 'reversed_on': voided[line['id']]}
                for line in group['lines'].values()
                if line['id'] in voided
            ]
        )
    return groups


def cleared_deliveries(entries):
    """Release the original number only when every line, including replacements, is void."""
    return {
        event: group['reversed_on']
        for group in delivery_groups(entries).values()
        if group['reversed_on']
        for event in group['events']
    }
