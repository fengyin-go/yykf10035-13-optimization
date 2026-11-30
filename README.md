# 航空气象情报协作台

观测站、气象中心和签派员协同采集气象观测数据、编制航线预警报告、发布航班简报并进行情报质量评估与归档。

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
| 观测站点 | `station` | 站点 | 站点名称、站点代码、经纬度 |
| 气象观测 | `observation` | 观测记录 | 观测站点、气温、气压 |
| 气象报告 | `report` | 报告单 | 报告类型、发布单位、有效时段 |
| 航线预警 | `route_alert` | 预警单 | 航线编号、预警类型、影响航段 |
| 航班简报 | `flight_briefing` | 简报 | 航班号、起降机场、计划时刻 |
| 仪器管理 | `instrument` | 仪器 | 仪器名称、型号规格、安装位置 |
| 数据校准 | `calibration` | 校准记录 | 校准对象、校准方法、原始数值 |
| 质量评估 | `quality` | 评估记录 | 评估对象、评估标准、数据完整率 |
| 情报归档 | `archive` | 归档记录 | 归档编号、情报类型、原始数据 |
| 交叉验证 | `com_audit` | 验证记录 | 验证对象、对比来源、偏差阈值 |
| 趋势分析 | `trend_analysis` | 分析报告 | 分析对象、分析时段、分析指标 |
| 特情记录 | `incident` | 特情 | 特情类型、发生时间、影响程度 |
| 值班日志 | `shift_log` | 日志 | 值班日期、值班人员、接班人员 |
| 设备运维 | `capacity` | 设备 | 设备名称、所属站点、上次保养 |
| 数据同步 | `data_sync` | 同步记录 | 同步来源、同步对象、同步频率 |
| 预警发布 | `notification` | 发布记录 | 预警内容、发布范围、发布渠道 |
| 人员培训 | `training` | 培训记录 | 培训主题、培训对象、培训日期 |
| 手册维护 | `regulation` | 手册 | 手册名称、版本号、修订日期 |
| 系统集成 | `integration` | 集成记录 | 集成对象、对接协议、数据格式 |
| 周期复盘 | `review_cycle` | 复盘记录 | 复盘周期、覆盖范围、数据准确率 |

## 约定

- 全部模块共享 `frontend/src/views/WorkbenchView.vue` 和一套资源路由。
- 后端各业务模块位于 `backend/app/services/`，业务字段及动作由各服务声明。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 低分站点批量送审

质量评估页内嵌批量送审面板：值班员按线路（如北线）多选低分站点一次提交，
系统按"分站送审凭据"（站点+评估轮次独立核算）把整改提醒交气象中心审核。

- 断线重试已送站沿用原单号，待送站可单独接续，扫描不会重复开预警。
- 预警发布核准送审提醒时按凭据校验站点、评估轮次和收件方。
- 渠道确认未办结时提交更正评分：原发布记录保留原评分与接收范围供回查，
  更正凭据另行送出（60 分以上不再发低分警告），不影响其他站点。
- 评估页可核实原提醒送达状态、核对接收资格或单独关闭；
  汇总将已送达、等审核、已关闭站数分开统计并与预警发布保持一致。

接口位于 `/api/cross/quality/submissions/*` 与 `/api/cross/notification/{id}/confirm-receipt`，
全流程验证脚本：`cd backend && .venv/bin/python scripts/verify_submission_flow.py`。

