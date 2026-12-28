from pathlib import Path
import re

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_online_document_connections_and_dynamic_files_cannot_use_static_proxy():
    config = (REPOSITORY_ROOT / 'nginx.prod.conf').read_text(encoding='utf-8')
    guarded = config.index('location ~ ^/office/(?:[^/]+/)?(?:doc|cache|downloadas|savefile|printfile|downloadfile|upload)/')
    static = config.index('location /office/')
    assert guarded < static
    assert 'location ^~ /office/' not in config
    block = config[guarded:static]
    assert 'proxy_pass $api_upstream$request_uri;' in block
    assert 'proxy_set_header Upgrade $http_upgrade;' in block
    static_block = config[static:config.index('\n  }', static)]
    assert 'proxy_set_header Upgrade "";' in static_block
    assert 'proxy_set_header Connection "";' in static_block
    assert 'if ($uri !~' in static_block and 'return 403;' in static_block
    assert '(EIO|transport)' in static_block


def test_retired_indonesia_materials_has_no_dedicated_proxy():
    config = (REPOSITORY_ROOT / 'nginx.prod.conf').read_text(encoding='utf-8')
    assert '/api/indonesia-materials' not in config


def test_huakang_b_jp_file_routes_have_scoped_budget_without_relaxing_other_reads():
    config = (REPOSITORY_ROOT / "nginx.prod.conf").read_text(encoding="utf-8")
    pattern = r"^/api/huakang-b-jp/(?:references/(?:schedule|price|confirmed)(?:/clear)?|preview|export)$"
    start = config.index("location ~ " + pattern)
    block = config[start:config.index("\n  }", start)]
    assert "client_max_body_size 55m;" in block
    assert "proxy_read_timeout 270s;" in block
    assert "proxy_read_timeout 30s;" in config[config.index("location /api/"):]
    assert start < config.index("location /api/")
    for suffix in ("preview", "export", "references/schedule", "references/confirmed/clear"):
        assert re.match(pattern, "/api/huakang-b-jp/" + suffix)
    for path in ("/api/customer-order-ledger/exports", "/api/huakang-b-jp/exports", "/api/huakang-b-jp/references"):
        assert not re.match(pattern, path)


def test_customer_order_proxy_accepts_real_batches_and_long_running_excel_work():
    config = (REPOSITORY_ROOT / "nginx.prod.conf").read_text(encoding="utf-8")
    customer_order_start = config.index("location ~ ^/api/customer-orders/")
    generic_api_start = config.index("location /api/")
    customer_order_block = config[customer_order_start:generic_api_start]
    ledger_pattern = next(
        line.strip().removeprefix("location ~ ").removesuffix(" {")
        for line in config.splitlines()
        if line.strip().startswith("location ~ ^/api/customer-order-ledger/(?:imports/")
    )
    for route in ("schedule", "workbooks"):
        for action in ("import", "export"):
            assert re.fullmatch(ledger_pattern, f"/api/customer-order-ledger/{route}/buzzbee/{action}")
    assert not re.fullmatch(ledger_pattern, "/api/customer-order-ledger/workbooks/dickie/import")
    assert not re.fullmatch(ledger_pattern, "/api/customer-order-ledger/workbooks/buzzbee/revision")

    assert "client_max_body_size 128m;" in config
    assert customer_order_start < generic_api_start
    assert "proxy_send_timeout 600s;" in customer_order_block
    assert "proxy_read_timeout 600s;" in customer_order_block


def test_pdf_rename_has_scoped_long_timeout_and_batch_upload_budget():
    config = (REPOSITORY_ROOT / "nginx.prod.conf").read_text(encoding="utf-8")
    start = config.index("location ~ ^/api/tools/pdf-rename/(?:preview|execute)$")
    generic = config.index("location /api/")
    block = config[start:generic]
    assert start < generic
    assert "client_max_body_size 205m;" in block
    assert "proxy_send_timeout 900s;" in block
    assert "proxy_read_timeout 900s;" in block
    assert "proxy_read_timeout 30s;" in config[generic:]


def test_shipping_schedule_workbooks_do_not_use_the_generic_30_second_timeout():
    config = (REPOSITORY_ROOT / 'nginx.prod.conf').read_text(encoding='utf-8')
    pattern = r'^/api/shipping/schedule-import/(?:preview|mapped|file)$'
    start = config.index('location ~ ' + pattern)
    block = config[start:config.index('\n  }', start)]
    assert start < config.index('location /api/')
    assert 'proxy_pass $api_upstream$request_uri;' in block
    assert 'proxy_read_timeout 120s;' in block and 'proxy_send_timeout 120s;' in block
    assert 'proxy_read_timeout 30s;' in config[config.index('location /api/'):]
    for action in ('history', 'delete-rows', 'mapped/extra'):
        assert not re.fullmatch(pattern, f'/api/shipping/schedule-import/{action}')


def test_shipping_mail_sync_has_a_scoped_timeout_matching_the_client():
    config = (REPOSITORY_ROOT / 'nginx.prod.conf').read_text(encoding='utf-8')
    client = (REPOSITORY_ROOT / 'src/api/shippingMail.ts').read_text(encoding='utf-8')
    start = config.index('location = /api/shipping/mail/account/sync {')
    block = config[start:config.index('\n  }', start)]
    timeout = re.search(r'proxy_read_timeout (\d+)s;', block)
    assert timeout is not None and int(timeout[1]) > 8 * 60
    sync_client = client[client.index('function syncShippingMailAccount'):client.index('function listShippingMailRuns')]
    client_timeout = re.search(r'timeout: ([\d_]+)', sync_client)
    assert client_timeout is not None and int(client_timeout[1]) == int(timeout[1]) * 1000
    assert 'proxy_pass $api_upstream$request_uri;' in block
    assert 'proxy_read_timeout 30s;' in config[config.index('location /api/'):]
