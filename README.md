# 藩泉 · 喷泉回水格漂叶光影区分

北埠花池由一名园务主管与四名巡视员照管。原用 `北埠回水巡簿.csv` 汇总格位告警。阴影和漂叶误报混在一起，告警错格容易扩大打捞，逆光时缺少可验证的无水画面对照。藩泉接收合成偏振和光谱指标、实物格位、无水对照及局部清理回执，向主管提供两条不同关闭路径。

## 启动与角色

```bash
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl -fsS http://localhost:18627/health
```

网关 18627、API 19627、数据库 18127，开放 `/openapi.json` 接口说明。Nginx、Python FastAPI、worker、PostgreSQL、Redis 五服务。域代码在 `backend/domain/`，数据库约束在 `backend/migrations/`。本机安装后端 requirements，配置 `PROJECT_ID`、`DATABASE_URL`、`REDIS_URL` 与 `JWT_SECRET`，执行 `uvicorn main:app` 与 `python -m core.queue_worker`。种子含花池两格和 72 条参考光谱。MIT License。

主管 `admin / admin-wangxu-demo` 开格位和对照库并签闭环，巡检员 `operator / operator-wangxu-demo` 登记观测、无水照片和打捞，观察者 `viewer / viewer-wangxu-demo` 核对结果。先登录 `/auth/login` 取得 JWT Bearer。

## 日常剧本

1. 07:50 查 `FOUNT-NORTH` 的 `CELL-1` 和 `CELL-2`，核对实物标记及每格回收质量上限。
2. 08:00 在一号格登记偏振竖、横分量 0.23、0.12 与 0.92 眩光，送 worker 评估。
3. 08:10 查看模型为阴影候选；强光时必须留同一格无水照片。错误标志或格上仍有水被拒。
4. 08:25 巡检员录入 `NO-FLOW-NW1` 见证与无叶画面，主管签阴影误报。
5. 08:40 二号格录高近红外和纹理样本，预测为漂叶。
6. 08:50 局部打捞申报若超 160 g 或借另一格填写被拒。
7. 09:00 提交 120 g 与清理后回执，主管签叶子清理完成，留两种处理证据供核看。

## 参考样本分组与候选模型验收

同一实物来源（同一处采集）的光谱若同时进训练与验收，识别率会虚高。参考样本带 `source_group`（实物来源组，`POST /spectral-history` 可带 `source_group`/`source`/`group` 等字段，缺省以样本编号自成一组）；验收拆分以整组为单位，同组绝不跨训练与验收两边，报告 `split.train_groups` 与 `split.validation_groups` 可核对。

- 验收：`POST /candidate-models`（别名 `/model-candidates`、`/model-acceptances`、`/acceptances`、`/candidates`、`/acceptance-runs`）由主管或巡检员提交，自动做分组拆分、用训练组拟合同一套 RBF SVM、在验收组上逐样本判分，返回验收报告。报告必带两类识别率 `leaf_recall` 与 `shadow_recall`（亦给 `recall_leaf`/`leaf_hit_rate`/`leaf_recognition_rate` 等等价字段）、`passed` 与启用状态 `enabled`，以及 `per_sample` 逐样命中。也可用 `validation_groups`（或 `acceptance_groups`/`holdout_groups`/`test_groups`）显式指定验收组。
- 启用：`POST /candidate-models/{code}/enable`（别名 `/candidates/{code}/enable`、`/activate`、`/promote`、`/acceptances/{code}/enable`、`/acceptance-runs/{id}/enable`，仅主管）。漂叶与阴影识别率**各到 0.90** 才置 `enabled=true` 并写 `model_ledger`；任一不足返回 409 并附两类百分比，候选保持未启用。
- 更正与失效重算：`PATCH/PUT /spectral-history/{code}`（亦接受 `POST /spectral-history/{code}`、`/spectral-history/{code}/correction`、`/spectral-corrections`、`PATCH /spectral-examples/{code}`，仅主管）更正样本特征、标签或来源组。更正入账后，所有**尚未启用**候选的当前验收结果置 `invalid`（`GET /acceptance-runs/{id}` 可查），并按更正后的样本立即重算新的 `current` 验收；已启用候选不受影响，其训练行在 `candidate_reference_examples` 中冻结。
- 入账顺序：更正与启用可在 `POST /model-ledger`（别名 `/model-governance/submit`、`/governance/submit`、`/candidate-models/submit`）一次提交，体为 `{"operations":[...]}` 或 `{"correction":{...},"enable":{...}}`；每笔写入只增账本 `model_ledger.seq`，并以咨询锁串行化，**同时提交时严格按入账序号顺序执行**。`GET /model-ledger`（主管）查看账本。
- 值班判分路由：候选启用前，`POST /alerts/{code}/diagnosis` 的 worker 仍用全部参考样本的原模型（`spectral_diagnoses.model_source='original'`、`training_rows=72`）；启用后新判分改用已启用候选的冻结训练集（`model_source='candidate'`，带 `candidate_code` 与 `acceptance_id`）。

特征为偏振差比、近红外与红光差比、纹理及双偏振总亮度。标准化后使用 RBF SVM，每类至少 12 个审核样本，固定概率拟合随机状态。置信低于 0.79 或眩光不低于 0.80 强制无水证据，物理核确认可覆盖模型候选，清理记录后不能回写干预前无水画面。光谱标签和结论在 `signatures.py`、`closures.py` 与迁移约束定义。
