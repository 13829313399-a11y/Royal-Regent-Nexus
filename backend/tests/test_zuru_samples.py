"""Synthetic Huakang sample orders. Do not put private source workbooks in git."""
from datetime import date

import openpyxl
import pytest

from app.services import customer_order_history as history, customer_order_ledger as ledger
from app.services import customer_order_zuru as parser
from app.schemas.customer_order_ledger import HistorySelection
from test_customer_order_ledger import db, engine
from test_customer_order_zuru_unified import data
from test_zuru_workshops import weekly, batch, generate, plan


def sample(*items, legacy=False):
    book = openpyxl.Workbook()
    s = book.active
    s.title = 'Sample PO'
    book.create_sheet('Sheet2')
    for cell, value in {
        'H1': 'ZURU INC', 'D2': 'PURCHASE ORDER', 'A7': 'Date:', 'C7': '2026-12-02',
        'I7': 'Shipment Date:', 'J7': '2027-01-02', 'A8': 'Zuru Toys Order #', 'C8': 'ZMPO268888',
        'A9': 'Customer Name:', 'I9': 'Shipment Type:', 'A10': 'Customer PO #',
        'I10': 'Shipment Terms:', 'J10': 'EX-FACTORY',
        'B14': 'Num' if legacy else 'ZURU Num', 'C14': 'Description' if legacy else 'Ref. Num',
        'I14': 'Unit Price', 'J14': 'TOTAL', 'I15': 'US$', 'J15': 'US$',
    }.items():
        s[cell] = value
    if legacy:
        s['F14'], s['F15'] = 'QTY', 'PCS'
    else:
        s['G14'] = 'QTY/Set'
    for sku, f, g, h in items:
        s.append([None, sku, 'Display 24PCS/CTN', None, None, f, g, h])
    s.append(['备注：样品要求'])
    s.append(['CUSTOMER ITEM #'] + [None]*8 + ['=#REF!'])
    return book


def orders(book, *other, source=None, factory='huakang-d'):
    args = batch('15784', '15784', factory=factory, books=[('旧表.xlsx', data(source or weekly()))])
    args['po_files'] = [('input.xlsx', data(book)), *other]
    return args


def save(db, p, files=()):
    return ledger.import_preview(db, preview=p, files=files, source_kind='formal',
                                 actor='test', reason='', controls={})


def test_sample_split_before_workshop_filter_and_explicit_pcs():
    raw = sample(('77902-S001', 240, '不要外盒', None), ('15784-S001', None, '80个满PDQ(即480PCS)', '邮寄'),
                 ('15784-S001', '22套散件(共154pcs)', None, None))
    book, _, p = generate(orders(raw))
    assert [(r['reference_no'], r['quantity']) for r in p['rows']] == [('ZMPO268888-20', '480'), ('ZMPO268888-30', '154')]
    assert all(r['order_type'] == '样板单' and not r['unit_price_usd'] and not r['po_no'] for r in p['rows'])
    assert 'G17' in book['样板单明细']['K2'].value
    assert book['样板单明细']['G2'].value == '邮寄'
    assert book['15784 系列_新单']['M2'].value.date() == date(2027, 1, 2)
    assert '同日' not in book['插入位置']['H2'].value
    a, _, p = generate(orders(raw, source=weekly('77902', '77902'), factory='huakang-a'))
    assert [r['reference_no'] for r in p['rows']] == ['ZMPO268888-10']
    assert a['77902_新单']['I2'].value == 240
    assert '插入位置' not in a


def test_no_conversion_or_posting_for_sets_empty_displays_and_unassigned_sku(db):
    raw = sample(('15784-S001', '20套散件', '不带外壳', None),
                 ('15784-S001', '80个空PDQ', None, None), ('999999-S001', 20, None, None))
    book, _, p = generate(orders(raw))
    assert [r['quantity'] for r in p['rows']] == ['', '', '20']
    assert [c.value for c in book['样板单明细']['D'][1:]] == ['20套散件', '80个空PDQ', '20']
    assert book['新单数据'].max_row == 1 and not any(s.endswith('_新单') for s in book.sheetnames)
    saved = save(db, p)
    assert saved['unapplied_count'] == 3 and not saved['created_count']


def test_repeat_pack_variants_are_not_duplicates_but_repeat_files_are(db):
    raw = sample(('15784-S001', 420, '包装甲', None), ('15784-S001', 420, '包装乙', None))
    args = orders(raw)
    duplicate = ('duplicate.xlsx', args['po_files'][0][1])
    args['po_files'].append(duplicate)
    files = [(n, b, 'formal') for n, b in args['po_files']]
    book, _, p = generate(args)
    assert book['新单数据'].max_row == 3
    saved = save(db, p, files)
    assert saved['created_count'] == 2
    assert {i['data']['sample_requirements'] for i in saved['items']} == {'包装甲', '包装乙'}
    assert save(db, p, files)['created_count'] == 0
    src = weekly()
    for i in (1, 2):
        src.active.append([None, None, None, 'ZMPO268888', None, '/', '15784-S001', '样板', 420])
    existing, _, p = generate(orders(raw, source=src))
    assert existing['新单数据'].max_row == 1
    assert len({r['_zuru_sample_sources'] for r in p['rows']}) == 2
    parsed = history.preview(db, data(src), 'book.xlsx', 'huakang-d', 'zuru', 'ZURU')
    assert all(r['existing'] or r['blocked'] for r in parsed['rows'][-2:])


def test_legacy_split_archive_and_quantity_difference_cannot_create_new_demand(db):
    raw = sample(('15784-S001', 406, '', None), ('15784-S001', 62, '', None))
    src = weekly()
    src.active.append([None, None, None, 'ZMPO268888', None, 'ZMPO268888-10', '15784-S001', '样板', 376])
    old = src.create_sheet('15784已完成')
    old.append([c.value for c in src.active[1]])
    old.append([None, None, None, 'ZMP0268888-2', None, '/', '15784-S001', '样板', 62])
    book, _, p = generate(orders(raw, source=src))
    assert book['新单数据'].max_row == 1
    assert '376' in p['rows'][0]['_zuru_match_hold']
    assert p['rows'][1]['_zuru_completed']
    assert save(db, p)['unapplied_count'] == 2


@pytest.mark.parametrize('contract', ['ZMPO268888', 'ZMPO268888-1', 'ZMP0268888-2'])
@pytest.mark.parametrize('schedule_first', [False, True])
def test_manual_schedule_and_sample_do_not_duplicate_either_way(db, contract, schedule_first):
    src = weekly()
    src.active.append(['2026-12-02', 'Example', None, contract, None, '/', '15784-S001',
                       '样板', 20, None, None, None, '2027-01-02'])
    content = data(src)
    parsed = history.preview(db, content, 'history.xlsx', 'huakang-d', 'zuru', 'ZURU')
    item = parsed['rows'][-1]
    assert item['data']['order_type'] == '样板单'
    if schedule_first:
        migrate(db, parsed, content, item)
    book, _, p = generate(orders(sample(('15784-S001', 20, '', None), legacy=True), source=src))
    assert book['新单数据'].max_row == 1
    assert save(db, p)['created_count'] == int(not schedule_first)
    assert history.preview(db, content, 'history.xlsx', 'huakang-d', 'zuru', 'ZURU')['rows'][-1]['existing']
    assert db.query(ledger.Line).count() == 1


def migrate(db, parsed, content, item):
    history.confirm(db, parsed=parsed, content=content, fingerprint=parsed['fingerprint'],
                    selections=[HistorySelection(id=item['id'], status='active', opening_shipped_quantity='0')],
                    cutoff_date=date(2025, 1, 1), reason='确认原单', actor='test')


@pytest.mark.parametrize('schedule_first', [False, True])
def test_d_plan_short_sample_preserves_independent_reference(db, schedule_first):
    src = plan()
    src.active['E3'], src.active['BI3'], src.active['K3'] = 'ZMPO268888', 'ZMPO268888-10', 20
    content = data(src)

    def read():
        return history.preview(db, content, 'plan.xlsx', 'huakang-d', 'zuru', 'ZURU')

    if schedule_first:
        parsed = read()
        migrate(db, parsed, content, parsed['rows'][0])
    raw = sample(('10017BQ2-2024-S001', 20, '', None))
    book, _, p = generate(orders(raw, source=src))
    assert '正单_新单' not in book and book['新单数据'].max_row == 1
    assert save(db, p)['created_count'] == int(not schedule_first)
    assert read()['rows'][0]['existing']
    assert db.query(ledger.Line).count() == 1


def test_unreconciled_sample_amount_is_not_posted(db):
    raw = sample(('15784-S001', 10, '', None))
    raw.active['I16'], raw.active['J16'] = 2, 300
    book, _, p = generate(orders(raw))
    assert '300' in book['样板单明细']['H2'].value
    assert save(db, p)['unapplied_count'] == 1
    raw.active['J16'] = 20
    book, _, p = generate(orders(raw))
    assert save(db, p)['created_count'] == 1
    assert book['新单数据']['R2'].value == 20


def test_sample_requires_checked_detail_and_version():
    raw = sample(('15784-S001', 10, '说明', None))
    assert parser.parse_po('任意名称.xlsx', data(raw))['sample']
    raw.active['G16'] = 12
    with pytest.raises(ValueError, match='两个可能的数量'):
        parser.parse_po('input.xlsx', data(raw))
    raw.active['G16'] = '=1+1'
    with pytest.raises(ValueError, match='公式'):
        parser.parse_po('input.xlsx', data(raw))
    raw.active['G16'] = '说明'
    with pytest.raises(ValueError, match='厂区'):
        parser.create_rows([('x.xlsx', data(raw))], '2026-12-15', None, factory_id='huaxing')
    alternative = data(sample(('15784-S001', 11, '更改', None)))
    result, _, p = generate(orders(raw, ('second.xlsx', alternative)))
    assert all('版本' in r['_zuru_hold'] for r in p['rows'])
    assert result['新单数据'].max_row == 1



def test_legacy_manual_contract_keeps_prior_line_and_original_shipped_fact(db):
    # Reproduce an earlier migration whose contract had a local split number.
    src = weekly()
    src.active['D2'], src.active['F2'] = '4500999001-1', '4500999001-10'
    content = data(src)
    _, _, p = generate(batch('15784', '77902', books=[('old.xlsx', content)]))
    assert p['rows'][0]['_zuru_existing']
    old = dict(p['rows'][0], reference_no='4500999001-1', contract_no='4500999001-1',
               source_sku='4500999001-10', history_migration={'sheet': src.active.title})
    assert save(db, dict(p, rows=[old]))['created_count'] == 1
    item = db.query(ledger.Line).one()
    item.shipped_quantity = 1
    db.flush()
    assert save(db, p)['created_count'] == 0
    assert db.query(ledger.Line).one().shipped_quantity == 1
    parsed = history.preview(db, content, 'old.xlsx', 'huakang-d', 'zuru', 'ZURU')
    assert parsed['rows'][0]['existing']


def test_order_only_sample_does_not_inherit_production_price(db):
    from app.services.customer_order_generation import preview_ledger_only
    raw = data(sample(('15784-S001', 40, None, None)))
    p = preview_ledger_only(customer_code='zuru', factory_id='huakang-d', received_date='2026-12-20',
                            po_files=[('test.xlsx', raw)],
                            po_price_reference=dict(factory_id='huakang-d', customer_code='zuru', revision=1,
                                                    file_name='price.xlsx', sha256='a'*64,
                                                    entries=[dict(product_no='15784-S001', price='99', currency='USD',
                                                                  row=2, start='', end='', customer_name='', po_no='')]))
    row, = p['rows']
    assert row['order_type'] == '样板单' and not row['unit_price_usd']
    assert save(db, p)['created_count'] == 1
    assert save(db, p)['created_count'] == 0
