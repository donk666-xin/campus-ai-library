# Development Guide

后端 Python 3.12，前端 Node.js 24；数据库 PostgreSQL 18 + pgvector 0.8.2。先阅读 [架构](architecture.md)、[权限](permissions.md) 和 [安全指南](security.md)。所有配置来自根目录 `.env` 或进程环境，不写死学校或生产凭证。

## 本地环境

仓库根目录执行 `python scripts/setup_env.py`，已有 `.env` 不会被覆盖。运行基础服务：

```bash
docker compose -f compose.yaml -f compose.dev.yaml up -d postgres redis minio storage-init
python -m venv .venv
```

激活虚拟环境：PowerShell 使用 `.\.venv\Scripts\Activate.ps1`；Linux/macOS 使用 `source .venv/bin/activate`。以下命令均在激活环境后运行：

```bash
python -m pip install -r apps/api/requirements-dev.lock
python -m pip install --no-deps -e apps/api
alembic -c apps/api/alembic.ini upgrade head
python -m app.bootstrap --email owner@example.edu --name OWNER
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

另一个终端运行 `python -m app.documents.worker`，需激活同一环境并安装 Tesseract 中文/英文语言包。原生解析的安全资源限制与 Linux 容器有所不同；真实部署用锁定容器环境。第三个终端：

```bash
cd apps/web
npm ci
npm run dev
```

原生 API 的 `DATABASE_URL` / `REDIS_URL` / `S3_ENDPOINT` 使用本机地址；Compose 分别构造内部地址，不使用原生连接串。日常原生 API 最好另设 `campus_app` 运行连接，迁移/OWNER 初始化才用管理账号；不要向外开放开发服务。

本地语义功能执行 `python scripts/prepare_embedding_model.py`，设置 `EMBEDDING_MODEL_DIR` 为模型绝对路径；API 和 Worker 指向同一目录。模型资产与 `.local`、`.env` 不进入 Git。

## 检查

`python -m unittest discover -s scripts -p 'test_*.py'` 可独立检查首次配置生成，无需数据库、Docker 或 API Key。

创建专用空测试数据库，例如 `campus_test`，管理测试账号需能创建 schema/扩展，数据库还须存在 `campus_app` 角色。设置 `TEST_DATABASE_URL` 与 `DATABASE_URL` 指向它，`ENVIRONMENT=test`、独立测试 `SECRET_KEY`。迁移脚本只接受数据库名以 `_test` 结尾且没有用户数据的库；测试账号切勿拥有生产权限。

```bash
python scripts/check_migrations.py
python -m ruff check apps/api scripts
python -m ruff format --check apps/api scripts
python -m pytest apps/api/tests -q
```

在 `apps/api` 执行 `python -m mypy app`。在 `apps/web` 执行：

```bash
npm run typecheck
npm run lint
npm run test:reader
npm run test:ai
npm run test:payments
npm run check:reader-performance
npm run build
```

生产构建由 Next.js 的 Webpack 模式完成。当前锁定版本的 Turbopack 在 Windows 验证时处理阅读器 CSS 的子进程退出。

真实集成变量：`TEST_REDIS_URL` 指向专用 Redis；`TEST_S3_ENDPOINT` 指向隔离测试 MinIO（CI 使用仅测试的 test-access/test-secret）；PATH 中提供 Tesseract；`TEST_EMBEDDING_MODEL_DIR` 指向固定模型资产。没有这些服务时对应测试会跳过，不得据此声称集成通过。不要把共享生产桶交给测试。

迁移往返和全量测试不能并发操作同一个测试数据库。并发测试自行创建随机隔离 schema，通过不同连接验证支付回调、Star、上传配额和 Worker 租约；不是在一个共享事务中假装并发。

## 贡献约定

每阶段先检查代码和现有设计，说明目标与改动范围；只改相关模块。修改状态机、权限、对象归属或迁移时补充针对实际风险的测试。API 金额用整数最小单位，前端十进制字符串转换；AI 业务只调用 Gateway，搜索只通过 Service，支付通过 Provider。

提交前检查 `git status` / diff，避免提交真实密钥、数据库、用户文件、模型缓存和构建产物。贡献代码按 MIT 发布；不要提交无权分发的课程资料。安全问题遵循 [SECURITY.md](../SECURITY.md) 私下报告。CI 定义见 `.github/workflows/ci.yml`，本地未运行 CI 不代表远端检查已通过。
