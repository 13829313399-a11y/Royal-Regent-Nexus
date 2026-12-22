# 华康 C 半成品仓 R4 F1 隔离联调版

这是 22 个半成品仓页面的演练源码。主站路由、生产后端、权限、数据库迁移和现有布料仓保持原样。此目录不接入主站构建。请勿把 candidate 整体复制到主工程，里面包含旧版共享依赖和脱敏的登录模块。

## 目录

- candidate 保存经核对的 306 个源文件，包括半成品仓前后端、测试和当时使用的依赖清单。保留原始换行，以便逐文件核对。
- harness/frontend-app 是独立 Vue 入口，使用模拟外壳和本地代理。harness/test_molding_sample_api.py 提供独立测试应用和虚构身份。它依赖 candidate/backend，与主站同名测试模块分开。
- 不包含已登录会话、预览账本、客户文件、默认密码、数据库快照、构建产物或生产配置。仅在隔离环境使用。请勿挂接任何已有业务库或复用主工程的环境文件。

## 在独立环境启动

使用装好本仓库依赖的独立检出目录和 Python 虚拟环境。若未安装，先在独立检出的仓库根执行 npm ci，在虚拟环境执行 python -m pip install -r tools/huakang-c-semi-trial/candidate/backend/requirements.txt。随后在仓库根运行以下 PowerShell 命令。

~~~powershell
Set-Location tools/huakang-c-semi-trial
node ../../node_modules/vite/bin/vite.js build --config harness/frontend-app/vite.config.ts
python -B preview.py
~~~

打开 http://127.0.0.19:17695/login，使用 supervisor 和终端显示的本次随机密码。演练库每次启动都会重建，按 Ctrl+C 正常退出时清理。端口占用时请先确认归属，不要停止其他人的服务。

进入工作看板核对 R4-FEE-01。原料收 50 片、发 40 片、耗 12 片，仓内剩 10 片、在外待核 28 片。成品计划 25 只、实收 7 只，待回 18 只。库存台账按单位分列。这里没有导入历史演练账本。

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

前端演练使用仓库根依赖，candidate/package-lock.json 仅用于追溯原隔离快照。

## 验证边界

原隔离版专项覆盖同单配套发料、委外收发和费用、盘点、锁账、冲销、报表与资料维护。原版共享后端测试有 6 项缺少前置依赖，完整主工程联调、PostgreSQL、正式岗位和现场业务尚未验收。按点收量计费等仅为演示口径。审批人、最低费、赔偿、借料和锁后更正须另行定案。
