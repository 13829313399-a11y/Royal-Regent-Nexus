# 走货工作区隔离回归

在 web 目录安装锁定依赖后运行 `npm exec vite -- --config tests/fixtures/shipments/vite.config.ts`。打开 http://127.0.0.1:5196/tests/fixtures/shipments/performance.html 。测试服务器绑定回环地址，模拟会话、物料与走货 GET，拒绝写入，完全不连接业务侧车。

华兴模拟可编辑权限，华登模拟只读权限。两者都拒绝 HTTP 写入。走货明细包含 68 行完整电子表、失败与延迟详情、已合并箱数及多批次出库。其余 11 个路由由同一内存夹具提供合成资料。该入口用于浏览器 QA，不连接六厂真实数据库或真实业务文件。
