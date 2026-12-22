# 华康 C 半成品仓 R4 F1 隔离联调版

这是 22 个半成品仓页面的演练源码。主站路由、生产后端、权限、数据库迁移和现有布料仓保持原样。此目录不接入主站构建。请勿把 candidate 整体复制到主工程，里面包含旧版共享依赖和脱敏的登录模块。

## 目录

- candidate 保存经核对的 306 个源文件，包括半成品仓前后端、测试和当时使用的依赖清单。保留原始换行，以便逐文件核对。
- harness/frontend-app 是独立 Vue 入口，使用模拟外壳和本地代理。harness/test_molding_sample_api.py 提供独立测试应用和虚构身份。它依赖 candidate/backend，与主站同名测试模块分开。
- 不包含已登录会话、预览账本、客户文件、默认密码、数据库快照、构建产物或生产配置。仅在隔离环境使用。请勿挂接任何已有业务库或复用主工程的环境文件。

## 复核半成品仓专项

在本目录使用独立 Python 环境，先安装 candidate/backend/requirements.txt 及 pytest、httpx。下面的 PowerShell 命令仅供独立测试终端使用，测试夹具在 db 下创建临时虚构库并随用例清理。

~~~powershell
New-Item -ItemType Directory -Force db | Out-Null
$env:DATABASE_URL = 'sqlite:///:memory:'
$env:SEED_DEFAULT_ACCOUNTS = 'false'
$env:PYTHONPATH = (Resolve-Path candidate/backend).Path + ';' + (Resolve-Path harness).Path
$tests = (Get-ChildItem candidate/backend/tests/test_semi*.py).FullName
python -m pytest -q @tests
~~~

前端依赖由 candidate/package-lock.json 固定。独立入口配置见 harness/frontend-app/vite.config.ts。前端使用本机回环地址和独立的后端演练服务，单独构建不会生成演练账本，也不会恢复任何历史预览账号。

## 验证边界

原隔离版专项覆盖同单配套发料、委外收发和费用、盘点、锁账、冲销、报表与资料维护。原版共享后端测试有 6 项缺少前置依赖，完整主工程联调、PostgreSQL、正式岗位和现场业务尚未验收。按点收量计费等仅为演示口径。审批人、最低费、赔偿、借料和锁后更正须另行定案。
