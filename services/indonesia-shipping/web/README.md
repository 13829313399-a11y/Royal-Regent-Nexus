# 印尼走货明细独立前端

本包使用 Vue 3、Vue Router、Vite、Tailwind CSS 4 与 Reka UI，独立安装依赖。十二个业务路由共用权限、草稿拦截和 API 客户端。走货编辑表使用 TanStack Virtual 虚拟化可见行，保留多批次来源和装箱关系。

```powershell
npm ci
npm run typecheck
npm test -- --testTimeout=90000 --maxWorkers=2
$env:VITE_BASE_PATH='./'
npm run build
```

相对路径构建用于现有 Dockerfile 与启动脚本。Nexus 网关注入 base 与厂区 meta，独立部署使用 /api 代理及原账号入口。业务请求统一经过 `src/api/client.ts`。

## 验证

Vitest 直接测试工作树中的 Vue 组件、业务逻辑、68 个生产工具及模板，无需读取历史 Git 提交。货号供应商并发、采购和收货、周排期、生产和出库库存、走货异步保存及多批次装箱均有回归用例。排期侧车没有删除周次接口，前端不提供此操作。

`tests/stageOne.test.ts` 至 `tests/stageFour.test.ts` 包含真实路由/组件挂载。需要外部 Excel 或 WPS 样本的条件用例沿用各自环境变量。执行仓库根目录的 `python scripts/verify-indonesia-source.py` 可核对服务源码、模板、生产工具及 Vue 替代边界。

本地 12 页只读合成预览见[走货隔离夹具](tests/fixtures/shipments/README.md)。真实业务文件、账号和生产数据不进入夹具。
