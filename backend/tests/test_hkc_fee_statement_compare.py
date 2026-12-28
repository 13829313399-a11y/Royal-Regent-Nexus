"""Round-trip and manual review boundaries for synthetic processor workbooks."""
from app.services.fabric_statement_excel import compare, export
from test_fabric_settlements import xlsx


def synthetic():
    normal = dict(id='rec-20', order_id='WW-001', output_id='output-1', fkb_no='FKB-001',
        source_no='ENG-1', article_no='PART-001', item_code='FAB-001', voucher='SHIP-20',
        business_date='2026-12-02', physical_quantity='20', physical_unit='码',
        kind='NORMAL', amount='14.00', quantity='20', unit='码', unit_price='0.70', minimum='35')
    low = dict(normal, id='WW-001:output-1:min', kind='MINIMUM', amount='7.00',
               physical_quantity='0', quantity='0', unit_price='0')
    return dict(lines=[normal, low], preview_hash='preview', processor_name='模拟厂',
                start='2026-11-29', through='2026-12-10', payable='21.00')


def test_export_compares_back_without_collapsing_two_fees_on_same_receipt():
    view = synthetic()
    result = compare(view, export(view))
    assert result['missing'] == []
    assert [(r['system'], r['issues']) for r in result['checks']] == [('14.00', []), ('7.00', [])]


def test_one_aggregate_and_two_explicit_fee_types_but_no_amount_guessing():
    view = synthetic()
    simple = ['FKB 全号','货号','送货单号','金额']
    base = ['FKB-001','PART-001','SHIP-20']
    aggregate = compare(view, xlsx(simple, [*base,21]))
    assert aggregate['checks'][0]['system'] == '21.00' and aggregate['missing'] == []
    explicit = compare(view, xlsx([*simple,'费用项目'], [*base,14,'正常加工'], [*base,7,'最低消费补差']))
    assert [(r['system'], r['issues']) for r in explicit['checks']] == [('14.00',[]),('7.00',[])]
    ambiguous = compare(view, xlsx(simple, [*base,14], [*base,7]))
    assert all('人工核对' in '；'.join(r['issues']) and r['system'] is None for r in ambiguous['checks'])
    assert ambiguous['missing'] == ['rec-20','WW-001:output-1:min']


def test_disagreeing_identifier_is_never_replaced_with_a_plausible_amount():
    view = synthetic()
    header = ['追溯编号','订单号','FKB 全号','货号','费用项目','金额']
    a = ['rec-20','WW-001','FKB-001','PART-001','正常加工',14]
    for index, wrong in ((1,'WW-002'),(2,'FKB-002'),(3,'PART-002'),(4,'最低消费补差')):
        conflict = a[:]
        conflict[index] = wrong
        result = compare(view,xlsx(header,conflict))
        assert '冲突' in '；'.join(result['checks'][0]['issues'])
        assert result['checks'][0]['system'] is None and len(result['missing']) == 2
    unknown = compare(view,xlsx(header,['NO-TRACE',*a[1:]]))
    assert '追溯编号' in '；'.join(unknown['checks'][0]['issues']) and len(unknown['missing']) == 2
    no_trace = compare(view,xlsx(['订单号','FKB 全号','货号','金额'],['WW-001','FKB-002','PART-001',21]))
    assert '冲突' in '；'.join(no_trace['checks'][0]['issues'])
    duplicate = compare(view,xlsx(header,a,a))
    assert not duplicate['checks'][0]['issues']
    assert '疑似重复行' in duplicate['checks'][1]['issues'] and any(issue.startswith('重复配对') for issue in duplicate['checks'][1]['issues'])
    assert duplicate['missing'] == ['WW-001:output-1:min']
