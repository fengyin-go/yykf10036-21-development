# 文物修复协作台

文保单位、修复师和文物主管协同登记文物信息、评估病害程度、制定修复方案、跟踪修复实施并管理修复材料与影像档案。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 文物登记 | `relic_registry` | 文物 | 文物名称、年代、材质 |
| 病害评估 | `condition_eval` | 评估单 | 文物名称、病害类型、受损程度 |
| 修复方案 | `restoration_plan` | 方案 | 方案编号、文物名称、修复目标 |
| 修复实施 | `treatment` | 实施记录 | 修复部位、处理工艺、使用材料 |
| 材料管理 | `material` | 材料 | 材料名称、规格型号、供应商 |
| 环境监测 | `environment` | 监测记录 | 监测区域、温度、湿度 |
| 展出管理 | `exhibition` | 展品 | 展品名称、展出地点、起止日期 |
| 保险登记 | `insurance` | 保险单 | 保险单号、承保文物、保额 |
| 运输记录 | `transportation` | 运输单 | 运输编号、文物名称、起运地点 |
| 影像采集 | `photogrammetry` | 采集记录 | 采集对象、采集方式、分辨率 |
| 研究记录 | `research` | 研究课题 | 研究课题、研究文物、研究人员 |
| 借展管理 | `loan_manage` | 借展单 | 借展单位、借展文物、借展期限 |
| 专家会审 | `expert_review` | 会审记录 | 会审主题、参与专家、会审日期 |
| 档案归档 | `archive_doc` | 档案 | 档案编号、档案类型、关联文物 |
| 捐赠记录 | `donation` | 捐赠单 | 捐赠方、捐赠文物、评估价值 |
| 实训管理 | `internship` | 实训记录 | 实训主题、实训对象、指导教师 |
| 宣传教育 | `outreach` | 活动 | 活动主题、受众群体、活动形式 |
| 法规追踪 | `legal` | 法规 | 法规名称、发布机构、生效日期 |
| 资金管理 | `funding` | 资金单 | 资金编号、资金来源、拨付金额 |
| 风险防控 | `risk_control` | 防控记录 | 防控对象、风险类型、风险等级 |

## 约定

- 全部模块共享 `frontend/src/views/WorkbenchView.vue` 和一套资源路由。
- 后端各业务模块位于 `backend/app/services/`，业务字段及动作由各服务声明。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 释读证据包

研究课题结题时，按引用关系把本研究实际引用、且允许归档留存的档案打包成可下载的证据包，
供档案员持包核对并受理本次研究材料。实现在 `backend/app/services/evidence.py`，路由挂在 `/api/evidence`。

| 接口 | 说明 |
| --- | --- |
| `GET /api/evidence/research/{id}/package` | 下载 zip 证据包：`manifest.json` + `files/*.json` |
| `GET /api/evidence/research/{id}/manifest` | 预览清单，不下载文件 |
| `GET /api/evidence/research/{id}/scope` | 研究维度收件范围：已核收、冲突、待补 |
| `GET /api/evidence/archive/{id}/scope` | 档案维度反查引用它的研究与收件状态 |
| `POST /api/evidence/research/{id}/receive` | 上传同一包或补正版（请求体直接是 zip/JSON） |
| `POST /api/evidence/archive/{id}/correct` | 更正图页位置/采样编号 |
| `POST /api/evidence/research/{id}/credentials` | 为无合规来源的附件重新生成交付凭据 |

约束：

- 包内只放实际引用、归档留存为「允许」、且关联文物与本研究一致的档案；另件文物、未留存批准的档案不出包。
- 每项附件在同一研究下只正式受理一次，并发上传由进程内锁串行化；重复上传沿用原回执。
- 回执冻结受理当时的图页位置与采样编号，档案事后更正不改写旧回执，只标记为已后改。
- 受理结果回写研究课题的「研究待办」「待补引用」「证据包收件状态」字段。
- 演示数据：研究 4「纸本修复释读研究」，片段 A/B 两份附件，档案 4（片段 B，采样编号曾更正）、
  档案 5（片段 A，已核对）、档案 6（另件文物）、档案 7（未获归档留存）。
