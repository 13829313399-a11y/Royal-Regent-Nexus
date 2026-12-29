"""Every published migration must have an unambiguous graph identity."""
import ast
from pathlib import Path
from alembic.config import Config
from alembic.script import ScriptDirectory


def test_unique_revisions_and_jp_follows_both_cutting_and_carton_branches():
    backend = Path(__file__).resolve().parents[1]
    revisions = {}
    for path in (backend / 'alembic/versions').glob('*.py'):
        tree = ast.parse(path.read_text(encoding='utf-8-sig'))
        for node in tree.body:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
            if any(isinstance(t, ast.Name) and t.id == 'revision' for t in targets):
                revision = ast.literal_eval(node.value)
                assert revision not in revisions, f'{revision}: {revisions.get(revision)} and {path.name}'
                revisions[revision] = path.name
    config = Config(str(backend / 'alembic.ini'))
    config.set_main_option('script_location', str(backend / 'alembic'))
    graph = ScriptDirectory.from_config(config)
    assert graph.get_heads() == ['20261229_injection_center']
    assert graph.get_revision('20261229_injection_center').down_revision == '20261224_shipping_fabric_merge'
    assert set(graph.get_revision('20261224_shipping_fabric_merge').down_revision) == {
        '20261217_fabric_reasons', '20261224_shipment_exclusions',
    }
    assert graph.get_revision('20261224_shipment_exclusions').down_revision == '20261216_shipping_factories'
    assert graph.get_revision('20261216_shipping_factories').down_revision == '20261215_shipment_confirm'
    assert graph.get_revision('20261215_shipment_confirm').down_revision == '20261208_po_prices'
    assert set(graph.get_revision('20261215_fabric_merge').down_revision) == {
        '20261208_po_prices', '20261213_fabric_spool_flow',
    }
    assert graph.get_revision('20261213_fabric_spool_flow').down_revision == '20261207_fabric_periods'
    assert graph.get_revision('20261207_fabric_periods').down_revision == '20261207_fabric_spools'
    assert graph.get_revision('20261207_fabric_spools').down_revision == '20261206_fabric_budget'
    assert graph.get_revision('20261206_fabric_budget').down_revision == '20261202_planning_merge'
    assert graph.get_revision('20261208_po_prices').down_revision == '20261207_schedule_merge'
    assert set(graph.get_revision('20261207_schedule_merge').down_revision) == {'20261202_planning_merge', '20261206_0204', '20261206_0207'}
    assert set(graph.get_revision('20261202_planning_merge').down_revision) == {'20261130_0206', '20261125_0210'}
    assert graph.get_revision('20261130_0206').down_revision == '20261130_0205'
    assert graph.get_revision('20261130_0205').down_revision == '20261129_0204'
    assert graph.get_revision('20261129_0204').down_revision == '20261124_0203'
    assert graph.get_revision('20261125_0210').down_revision == '20261125_0209'
    assert graph.get_revision('20261125_0209').down_revision == '20261125_0208'
    assert graph.get_revision('20261125_0208').down_revision == '20261125_0207'
    assert graph.get_revision('20261125_0207').down_revision == '20261125_0206'
    assert graph.get_revision('20261125_0206').down_revision == '20261125_0205'
    assert graph.get_revision('20261125_0205').down_revision == '20261125_0204'
    assert graph.get_revision('20261125_0204').down_revision == '20261124_0203'
    assert graph.get_revision('20261124_0203').down_revision == '20261124_0202'
    assert graph.get_revision('20261124_0202').down_revision == '20261123_shipping_merge'
    assert set(graph.get_revision('20261123_shipping_merge').down_revision) == {'20261121_inj_merge', '20261114_0201'}
    assert set(graph.get_revision('20261121_inj_merge').down_revision) == {'20261119_0197', '20261116_inj_retire'}
    assert graph.get_revision('20261116_inj_retire').down_revision == '20261116_0195'
    assert set(graph.get_revision('20261119_0197').down_revision) == {'20261116_0195', '20261119_0196'}
    assert graph.get_revision('20261119_0196').down_revision == '20261110_0194'
    assert graph.get_revision('20261116_0195').down_revision == '20261110_0194'
    assert graph.get_revision('20261110_0194').down_revision == '20261107_0193'
    assert graph.get_revision('20261107_0193').down_revision == '20261104_0192'
    assert graph.get_revision('20261104_0192').down_revision == '20261104_0191'
    assert graph.get_revision('20261104_0191').down_revision == '20261104_0190'
    assert graph.get_revision('20261104_0190').down_revision == '20261102_0189'
    assert graph.get_revision('20261102_0189').down_revision == '20261102_0188'
    assert graph.get_revision('20261102_0188').down_revision == '20261030_0187'
    assert graph.get_revision('20261030_0187').down_revision == '20261030_0186'
    assert graph.get_revision('20261030_0186').down_revision == '20261028_0185'
    assert graph.get_revision('20261028_0185').down_revision == '20261026_0184'
    assert graph.get_revision('20261023_0176').down_revision == '20261022_0175'
    assert graph.get_revision('20261022_0175').down_revision == '20261022_0174'
    assert graph.get_revision('20261022_0174').down_revision == '20261022_0173'
    assert graph.get_revision('20261022_0173').down_revision == '20261021_0172'
    assert set(graph.get_revision('20261021_0172').down_revision) == {'20261020_0171', '20261021_0169'}
    assert graph.get_revision('20261021_0169').down_revision == '20261019_0167'
    assert set(graph.get_revision('20261020_0171').down_revision) == {'20261019_0170', '20261020_0168'}
    assert set(graph.get_revision('20261020_0168').down_revision) == {'20261017_0167', '20261019_0167'}
    assert graph.get_revision('20261019_0167').down_revision == '20261016_0166'
    ancestry = {node.revision for node in graph.walk_revisions()}
    assert {'20261015_0163', '20261016_0163', '20261016_0165', '20261016_0166'} <= ancestry
    assert 'cutting_internal_periods' in revisions['20261015_0163']


def test_newer_revision_numbers_are_not_reused():
    backend=Path(__file__).resolve().parents[1]
    config=Config(str(backend/'alembic.ini'));config.set_main_option('script_location',str(backend/'alembic'))
    numbers = {}
    for node in ScriptDirectory.from_config(config).walk_revisions():
        suffix = node.revision.rsplit('_', 1)[-1]
        if suffix.isdigit() and int(suffix) >= 177:
            numbers.setdefault(suffix, set()).add(node.revision)
    # Existing shipping, customer schedule, carton and planning revisions retain their full IDs.
    assert {key: ids for key, ids in numbers.items() if len(ids) > 1} == {
        '0195': {'20261113_0195', '20261116_0195'},
        '0196': {'20261113_0196', '20261119_0196'},
        '0197': {'20261114_0197', '20261119_0197'},
        '0204': {'20261129_0204', '20261125_0204', '20261206_0204'},
        '0205': {'20261130_0205', '20261125_0205'},
        '0206': {'20261130_0206', '20261125_0206'},
        '0207': {'20261125_0207', '20261206_0207'},
    }
