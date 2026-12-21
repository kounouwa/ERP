# 财务工作台使用手册

独立 Vue 多页面网站。操作截图位于 `public/screens/`。后台截图取自隔离 SQLite 中的演示账号和样单。源码下载由 `scripts/package-system.mjs` 从 `release.json` 指定的 Git 提交生成，内容限于源代码、依赖及部署文档。

```powershell
npm.cmd ci
npm.cmd run dev
npm.cmd run build
```

开发地址为 `http://127.0.0.1:5175/`。构建产物在 `dist/`，使用能解析目录 `index.html` 的静态服务器部署到域名根路径。部署在其他主机时，可在构建前设置 `VITE_ERP_SITE_URL` 和 `VITE_ERP_ADMIN_URL`。

系统版本变化后，更新 `release.json`、部署步骤及受影响截图。重新构建会生成 ZIP、SHA-256 和下载元数据。

「按人员职责」的操作步骤在 `src/role-tutorials.js`，截图使用隔离数据库中的演示记录。部署后创建本地管理员、角色账号与项目，即可试用当前下载包提供的功能。
