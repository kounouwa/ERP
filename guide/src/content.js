import release from '../release.json'

export const tutorials = [
  [
    "overview",
    "工作台总览",
    "浏览项目预算、累计成本和待审批周报。",
    [
      "试点版先显示登录页，登录后工作台按岗位显示项目或经营汇总。以下截图来自早期演示版，当前操作见「按人员职责」。",
      "查看预算总额、累计项目成本、执行中项目和待审核周报四项指标。",
      "从预算与成本对比进入成本分析，或从近期项目进入项目台账。"
    ]
  ],
  [
    "projects",
    "搜索和导出项目台账",
    "用编号或名称找到项目，并导出当前筛选结果。",
    [
      "点击顶部「项目台账」。",
      "输入项目编号，例如 PRJ-026，或在状态下拉框选择「执行中」。",
      "点击行末的详情图标核对负责人、阶段及累计成本，再点「导出 CSV」下载筛选结果。"
    ]
  ],
  [
    "budgets",
    "读取预算版本",
    "核对冻结预算、已发生成本和剩余额度。",
    [
      "打开「预算管理」，查看冻结预算总额及执行率。",
      "按版本编号或项目名称筛选。",
      "对照「预算金额」「已发生成本」和「剩余额度」三列，点击行末查看版本详情。"
    ]
  ],
  [
    "timesheets",
    "查询工时审批状态",
    "检查项目线、行政线和退回状态。",
    [
      "打开「工时审批」，查询周报编号、填报人或项目。",
      "选「待审核」，分别查看项目线和行政线的通过状态。",
      "试点版在 Vue 前台提交工时、执行审批和处理退回，操作见「按人员职责」。"
    ]
  ],
  [
    "costs",
    "查看项目成本构成",
    "对照直接成本、分摊成本和预算执行率。",
    [
      "打开「成本分析」，先看累计、直接和间接成本三项汇总。",
      "在表格比较每个项目的直接成本、分摊成本及预算执行率。",
      "查看单项详情或导出 CSV。当前分摊金额为演示数据。"
    ]
  ],
  [
    "final-accounts",
    "查看项目决算",
    "对照冻结基线、项目成本与差异。",
    [
      "打开「项目决算」，筛选「已决算」或「待决算」。",
      "打开决算记录，核对预算基线、预算金额及项目成本。",
      "表格的差异为项目成本减预算金额。当前页面展示演示决算记录。"
    ]
  ],
  [
    "contact",
    "提交联系表单",
    "表单通过 Django API 保存到配置的数据库。",
    [
      "打开「联系表单」，填写联系人、邮箱、主题和详细说明。",
      "检查内容后点击「提交表单」。电话和单位或部门可选填。",
      "成功后记录页面显示的提交编号。测试时使用脱敏示例信息。"
    ]
  ],
  [
    "admin",
    "在后台查找和处理记录",
    "管理员可搜索提交内容，并更新处理状态。",
    [
      "进入 Django 中文后台，用部署时创建的超级管理员登录。",
      "点击「联系表单」模块下的「联系表单」，在搜索栏输入提交时的主题。",
      "打开记录，按需将处理状态更新为「处理中」或「已处理」，然后保存。"
    ]
  ]
]

export const deployment = [
  {
    "id": "environment",
    "title": "安装运行环境",
    "text": "在 Windows PowerShell 中操作。准备 Python 3.12 或以上、符合项目 Vite 要求的 Node.js（20 系列至少 20.19，22 系列至少 22.12）和 npm。MySQL 路径另需可用的 MySQL 8.4 本地或远程实例。",
    "blocks": [
      {
        "lang": "PowerShell",
        "code": "py --version\nnode --version\nnpm.cmd --version"
      }
    ],
    "links": [
      [
        "Python",
        "https://www.python.org/downloads/"
      ],
      [
        "Node.js",
        "https://nodejs.org/en/download"
      ],
      [
        "MySQL Community Server",
        "https://dev.mysql.com/downloads/mysql/"
      ]
    ]
  },
  {
    "id": "source",
    "title": "下载并解压源码",
    "text": "在下载页取得 ZIP。解压后进入同时包含 manage.py 与 frontend 目录的 erp-finance 文件夹，再创建虚拟环境及安装依赖。",
    "blocks": [
      {
        "lang": "PowerShell",
        "code": `Get-FileHash .\\${release.file} -Algorithm SHA256\nExpand-Archive .\\${release.file} -DestinationPath .\nSet-Location .\\erp-finance\npy -m venv .venv\n.\\.venv\\Scripts\\python.exe -m pip install -r requirements-django.txt`
      }
    ]
  },
  {
    "id": "database",
    "title": "配置数据库",
    "text": "选择试用或 MySQL 路径。在将运行 Django 的 PowerShell 窗口设置环境变量。MySQL 示例端口为 3306，填写实例的实际端口和应用账户密码。",
    "blocks": [
      {
        "lang": "PowerShell · SQLite 本地试用",
        "mode": "sqlite",
        "code": "$env:ERP_DJANGO_DB = 'sqlite'"
      },
      {
        "lang": "SQL · 由 MySQL 管理员一次性执行",
        "mode": "mysql",
        "code": "CREATE DATABASE erp_contacts CHARACTER SET utf8mb4;\nCREATE USER 'erp_app'@'127.0.0.1' IDENTIFIED BY '<替换成本机强密码>';\nGRANT ALL PRIVILEGES ON erp_contacts.* TO 'erp_app'@'127.0.0.1';"
      },
      {
        "lang": "PowerShell · Django 的连接配置",
        "mode": "mysql",
        "code": "Remove-Item Env:ERP_DJANGO_DB -ErrorAction SilentlyContinue\n$env:ERP_MYSQL_HOST = '127.0.0.1'\n$env:ERP_MYSQL_PORT = '3306'\n$env:ERP_MYSQL_DATABASE = 'erp_contacts'\n$env:ERP_MYSQL_USER = 'erp_app'\n$env:ERP_MYSQL_PASSWORD = Read-Host 'MySQL 应用账户密码'"
      }
    ]
  },
  {
    "id": "backend",
    "title": "迁移并启动 Django",
    "text": "创建超级管理员时按提示输入账号、邮箱和密码。确认 contacts 和 operations 迁移前均显示 [X]，保持终端运行。",
    "blocks": [
      {
        "lang": "PowerShell · 后端终端",
        "code": ".\\.venv\\Scripts\\python.exe manage.py migrate\n.\\.venv\\Scripts\\python.exe manage.py showmigrations contacts operations\n.\\.venv\\Scripts\\python.exe manage.py createsuperuser\n$env:DJANGO_DEBUG = '1'\n$env:DJANGO_CSRF_ORIGINS = 'http://127.0.0.1:5173'\n.\\.venv\\Scripts\\python.exe manage.py runserver 127.0.0.1:8010"
      }
    ]
  },
  {
    "id": "frontend",
    "title": "启动 Vue 前台",
    "text": "另开一个 PowerShell 窗口，在 erp-finance 根目录执行。前台默认监听 5173，开发代理将 /api 转发至 8010。",
    "blocks": [
      {
        "lang": "PowerShell · 前端终端",
        "code": "Set-Location frontend\nnpm.cmd ci\nnpm.cmd run dev"
      }
    ]
  },
  {
    "id": "verify",
    "title": "验证写入和后台查询",
    "text": "在本机 Vue 首页选择「超级管理员」，用部署时创建的账号登录。通过「管理后台」配置项目和人员，或在 Vue 的联系表单提交脱敏样单，再从 Django 后台按主题核对记录。",
    "links": [
      [
        "打开 Vue 前台",
        "http://127.0.0.1:5173/"
      ],
      [
        "打开 Django 后台",
        "http://127.0.0.1:8010/admin/"
      ]
    ]
  },
  {
    "id": "production",
    "title": "准备正式部署",
    "text": "前台构建后发布 frontend/dist，由 Web 服务器保留各页面的目录入口。部署时另行配置生产 WSGI 入口和服务，将同域下的 /api/、/admin/ 转发到 Django，并配置后台静态资源。正式实例应关闭 DEBUG，配置 HTTPS、持久密钥、允许域名、MySQL 备份和入口统一限流。本指南验证范围为本地部署。",
    "blocks": [
      {
        "lang": "PowerShell · 构建 Vue",
        "code": "Set-Location frontend\nnpm.cmd ci\nnpm.cmd run build"
      }
    ]
  }
]

export const questions = [
  [
    "后台「查看站点」打开 404 怎么处理？",
    "确认 Vue 开发服务已启动，并直接打开 http://127.0.0.1:5173/。自定义 Vue 地址时，给 Django 设置对应的 ERP_FRONTEND_URL。"
  ],
  [
    "登录后为什么看不到项目？",
    "系统按角色显示数据。项目成员请联系管理员分派项目，管理层在工作台查看部门汇总。全新安装后请先创建人员和项目。"
  ],
  [
    "MySQL 无法连接时怎么排查？",
    "先确认 MySQL 进程已启动，再核对主机、实际端口、库名、账号及其库内权限。若使用本机 3307 配置，请将 ERP_MYSQL_PORT 改为 3307，然后重跑迁移。"
  ],
  [
    "提交表单遇到 403 怎么办？",
    "核对访问前端的实际来源与 DJANGO_CSRF_ORIGINS 完全一致，包括域名和端口，并重启 Django。通过 Vue 页面提交可以自动获取 CSRF 令牌。"
  ],
  [
    "启动服务提示端口已占用怎么办？",
    "为 Django 和 Vue 指定未占用的端口。Django 端的 DJANGO_CSRF_ORIGINS 必须包含新前端来源，前端的 ERP_BACKEND_URL 必须指向新后端，ERP_FRONTEND_PORT 可设置新前端端口。"
  ],
  [
    "解压后是否自带后台账号或数据库？",
    "源码 ZIP 仅包含程序、迁移和文档。按部署教程创建自己的数据库与超级管理员。已有系统的真实表单和账号不会随源码包复制。"
  ]
]
