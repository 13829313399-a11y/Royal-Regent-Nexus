# 供应商质量管理

[业务地图](../../PROJECT_MEMORY.md) · QC 部首页的「供应商质量管理」卡片打开本厂看板。手机从[安装指引](../../public/iqc-entry/install.html)进入来料登记。

## 数据与权限

[双端业务、权限与归档合同](../business/supplier-quality-contract.md#数据与权限)规定草稿归属、照片可见范围、发布事务和评分口径。
从[部门卡片](../../src/data/enterpriseMock.ts)和[路由](../../src/router/index.ts)进入[页面](../../src/views/SupplierQualityView.vue)。[API 注册](../../backend/app/main.py)接入[厂区与操作鉴权](../../backend/app/api/supplier_quality.py)，由 `context` 和 `require` 复核会话和权限。
[分厂归档](../../backend/app/services/iqc/storage.py)加载本厂 [SQLite 结构](../../backend/app/services/iqc/schema.sql)；[发布与评分索引](../../backend/app/services/iqc/repository.py)和[评分规则](../../backend/app/services/iqc/business.py)承接正式记录。

## 开发与主线同步

[模块工作区、启动与同步约定](../business/supplier-quality-contract.md#开发与主线同步)列出专用分支、测试环境和双端地址。对应[开发启动器](../../scripts/iqc-dev.py)和[分支同步脚本](../../scripts/iqc-sync.sh)。

## 验证、迁移与将来部署

[模块回归](../../backend/tests/test_supplier_quality.py)覆盖分厂归档、显式拒绝和照片归属。[升级回归](../../backend/tests/test_supplier_quality_upgrade.py)覆盖评分、版本、游标、事务与隔离。[环境验证、历史库归属与私有卷恢复](../business/supplier-quality-contract.md#验证迁移与将来部署)列出上线前的独立验证和迁移授权。
