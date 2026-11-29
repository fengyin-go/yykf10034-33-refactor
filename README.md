# 赛事编排协作台

赛事经理、裁判组和参赛队伍协同编排赛程、登记比赛成绩、处理争议申诉并生成最终排名。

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
| 赛事管理 | `event` | 赛事 | 赛事名称、赛事类型、主办单位 |
| 参赛队伍 | `team` | 队伍 | 队伍名称、队长姓名、成员数量 |
| 赛程编排 | `schedule` | 赛程单 | 关联赛事、轮次、比赛日期 |
| 成绩登记 | `score` | 成绩单 | 关联赛程、队伍名称、得分项 |
| 排名统计 | `ranking` | 排名单 | 关联赛事、队伍名称、总积分 |
| 争议申诉 | `protest` | 申诉单 | 申诉队伍、关联赛程、申诉理由 |
| 场地管理 | `venue` | 场地 | 场地名称、场地类型、容纳人数 |
| 裁判管理 | `referee` | 裁判 | 裁判姓名、裁判级别、擅长项目 |
| 器材管理 | `equipment` | 器材 | 器材名称、规格型号、持用数量 |
| 志愿者管理 | `volunteer` | 志愿者 | 姓名、性别、联系电话 |
| 媒体管理 | `media` | 媒体申请 | 媒体名称、采访类型、申请日期 |
| 直播管理 | `broadcast` | 直播单 | 关联赛程、直播平台、解说人员 |
| 开闭幕式 | `ceremony` | 仪式单 | 仪式类型、举办日期、举办场地 |
| 兴奋剂检测 | `doping` | 检测单 | 受检队伍、受检人员、检测项目 |
| 医疗保障 | `medical` | 医疗记录 | 患者姓名、所属队伍、伤病类型 |
| 安保管理 | `security` | 安保单 | 安保区域、安保人员、执勤时段 |
| 票务管理 | `ticket` | 票务单 | 关联场地、票种类型、发行数量 |
| 赞助商管理 | `sponsor` | 赞助单 | 赞助商名称、赞助金额、赞助形式 |
| 队伍报到 | `team_checkin` | 报到单 | 队伍名称、报到日期、报到人员 |
| 证书制作 | `certificate` | 证书单 | 获奖队伍、证书类型、颁发日期 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 后端各业务模块位于 `backend/app/services/`，业务字段及动作由各服务声明。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 器材归还 × 仪式物资收尾交接

`equipment`（器材管理）与 `ceremony`（开闭幕式）共用 `app/services/handover.py`
里的收尾交接服务，收拢器材归还与物资交接的办理结果，接口统一挂在 `/api/_handover`：

| 接口 | 作用 |
| --- | --- |
| `POST /orders/open` | 打开某场仪式的物资交接，重复打开返回同一张单 |
| `POST /orders/complete` | 正式结束本次交接，重复结束返回同一份收尾结果 |
| `GET /orders` | 按仪式场次/状态查交接单，不同场次分开查 |
| `POST /returns/register` | 登记/取回器材回库结果，同一器材只回库一次 |
| `GET /returns` | 按场次/器材查归还结果 |
| `POST /returns/adjudicate` | 裁定在途回库「计入本次」或「留待补交」 |
| `POST /supplements/register` | 从原交接单查缺项办理补交（幂等） |
| `POST /supplements/complete` | 确认补交实物到位 |
| `GET /supplements` | 按场次/交接单/状态查补交记录 |
| `GET /outstanding` | 核对本场尚需补交的实物 |

语义要点：

- **既有行为不变**：器材台「确认归还」、仪式台「完成仪式」仍是原资源动作，
  返回字段保持 `{ ok, message, entry }`，只是挂钩登记同一份办理结果；
- **幂等**：同一器材重复回库只登记一次，归还没收到响应时重新打开原动作取回原结果；
  交接单按仪式一场一张，重复加载/重复完成不产生第二份收尾；
- **场次隔离**：办理正式交接必须查到对应器材与仪式，下一场同规格器材的
  领用/归还不会计入本场；
- **冲突裁定**：交接打开后、正式收尾前完成的回库，可在收尾前定清计入本次或留待补交。

前端在「器材管理」「开闭幕式」工作台底部提供「仪式物资收尾交接」面板
（`frontend/src/views/HandoverPanel.vue`），原表格与动作按钮保持不变。
