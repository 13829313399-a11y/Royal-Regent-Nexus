# Nexus 内置 QC_department

这是企业主系统唯一维护的 QC 源码，保留已确认的检验、统计和报表界面。运行、登录、厂区和权限统一由 Nexus 管理；不再另开独立 QC 系统。

主项目的 `npm run dev` 启动前端。另一个终端启动 API 后访问 `http://127.0.0.1:5173/`。Windows 也可用 `npm run dev:local` 统一管理前端、API 和文档 worker。启用 `QC_DEPARTMENT_MANAGED` 的 API 管理私有 QC 进程，业务数据使用配置的持久目录。 [项目启动命令](../../README.md#scripts)

详见 [接入说明](../../docs/business/qc-department-integration.md)。

## 照片标注

电脑验货、审核、汇总、报告和移动验货编辑统一调用 [`QcPhotoAnnotation.open`](qc-photo-annotation.js)。`qc-photo-shapes.js` 负责图形、文字和历史记录。两个入口页已引入所需脚本和样式。

```js
QcPhotoAnnotation.open({
  entryId, photos, currentIndex: 0, trigger,
  mode: canEdit ? 'edit' : 'readonly',
  onSave: saveAnnotations,
})
```

- 默认只读。编辑须由业务页确认权限并提供保存回调；单张 `annotationLocked` 和已合成的报告照片（`embedded: true`，使用 `src`）始终只读。
- 电脑端 `onSave({photoId, annotationVersion, annotations})` 返回服务端确认的照片；`pending` 用于离页保护。业务页在写入前复核权限与记录状态。
- 手机端传入 `mobile` 面板配置，`onSave(next, previous, message)` 同步返回是否接受本次编辑。草稿、设备存储和联网同步由 [移动验货](mobile-inspection/app.js) 管理。换图沿用同一面板，组件释放旧编辑器。
