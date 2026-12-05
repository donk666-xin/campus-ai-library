# Production Deployment / 部署与阶段升级

## V1 部署流程

新部署按 [README](../README.md) 生成 `.env`、启动 Compose、交互初始化 OWNER，再配置学校。当前迁移为 `0009_v1_completion`；已有部署按 [迁移指南](migrations.md) 显式运行新迁移，之后才启动新 API/Worker。下方“阶段更新”保留各版本的特殊注意事项，不应只升级到其中的旧版本。

基础能力不要求 AI Key 或模型资产；开启语义/RAG 时准备固定模型、让 API 与 Worker 读取同一目录。预计资源应依据资料大小、OCR比例和并发压测确定；本次没有测得可承诺的生产 QPS、用户容量或最低内存。

生产配置至少检查：

| 项目 | 要求 |
| --- | --- |
| 入口 | HTTPS；精确 PUBLIC_ORIGIN；COOKIE_SECURE=true；ENVIRONMENT=production |
| 数据库 | PostgreSQL18 + pgvector0.8.2；API 使用 campus_app，迁移账号不进入 Web |
| 存储 | 私有桶、独立 API/Worker 凭证，禁止匿名策略；MinIO root 仅初始化使用 |
| 密钥 | 独立 SECRET_KEY、AI_ENCRYPTION_KEY、数据库/Redis/S3 密钥；备份与数据库分离 |
| 站点 | 后台可配置名称、Logo、主题色、注册开关、学校、学院、专业、课程、类型 |
| 支付 | PAYMENT_PROVIDER=disabled；生产禁止 Sandbox，没有真实支付 Provider |
| 镜像 | 固定已验证 tag/digest；尤其替换 MinIO / mc 默认 latest；保留可恢复旧镜像 |
| 连接池 | DB_POOL_SIZE=5、DB_MAX_OVERFLOW=5，每个进程独立；扩容前计算连接总量 |
| 文件/流式 | 100MiB默认上传上限、Range、长连接超时、SSE不缓冲，不缓存私人响应 |

`SITE_NAME` 和 `REGISTRATION_ENABLED` 仅在没有数据库站点设置时作为默认；首次后台保存后以数据库为准。Logo 限256KB输入、400万像素，归一化到512×512以内PNG。单校配置来自 catalog_settings；多学校属于一个部署目录，不是互相隔离的多租户。

启动后运行只读检查：

```bash
docker compose ps -a
python scripts/check_deployment.py --origin http://localhost:3000
```

该脚本通过 Web 入口检查 API、数据库和 Redis 就绪以及站点元数据；不代替 OWNER、MinIO、OCR、模型、浏览器和备份恢复验收。migrate/storage-init 应成功退出，其他服务保持运行。CI 增加了 Compose 构建、启动和该检查，但本次未在本机或远端实际执行 CI。

## HTTPS 入口、真实 IP 与限流

默认 Web 只绑定宿主机 `127.0.0.1:3000`，数据库/Redis/MinIO 没有公网端口。选择可信 HTTPS 反向代理终止 TLS，域名、证书路径和密钥由部署者提供；不能把开发环境直接面向公网。

普通全文搜索和 Webhook 需要入口请求速率/连接限制。保留应用内账号/用户限流，但不要把未经处理的浏览器 X-Forwarded-For 作为可信身份。Next.js 转发链可能使 API 只看到一个代理 IP，导致全站共享认证 IP 配额。

一个可配置方案是宿主机 Nginx 将 `/api/` 直接转发到仅回环开放的 API，其他请求转发到 Web。新增私有 `compose.production.yaml`：

```yaml
services:
  api:
    ports: ["127.0.0.1:8000:8000"]
    environment:
      FORWARDED_ALLOW_IPS: ${TRUSTED_PROXY_IP:?Set the actual trusted proxy peer IP}
```

`TRUSTED_PROXY_IP` 填容器实际看到的可信代理地址（宿主机接入通常是 Docker 网桥网关，须在目标环境核实），不要使用任意公网段或直接信任 `*`。日后所有 Compose 命令都带 `-f compose.yaml -f compose.production.yaml`。不要修改监听为公网8000，也不要从不受信任的其他容器调用该端口。代理必须覆盖 X-Forwarded-For，而非保留用户伪造的链。

Nginx 配置片段（替换域名、证书并放入正确的 http/server 上下文；阈值是起点，需按校园 NAT 实测调整）：

```nginx
# http context
limit_req_zone $binary_remote_addr zone=campus_api:10m rate=10r/s;

server {
    listen 443 ssl;
    server_name library.example.edu;
    ssl_certificate /etc/nginx/certs/fullchain.pem;
    ssl_certificate_key /etc/nginx/certs/privkey.pem;
    add_header Strict-Transport-Security "max-age=31536000" always;
    client_max_body_size 100m;
    client_body_timeout 900s;

    location /api/ {
        limit_req zone=campus_api burst=40 nodelay;
        limit_req_status 429;
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        proxy_http_version 1.1;
        proxy_buffering off;
        proxy_request_buffering off;
        proxy_read_timeout 200s;
        proxy_send_timeout 900s;
    }
    location / {
        proxy_pass http://127.0.0.1:3000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        proxy_http_version 1.1;
    }
}
```

另配置80端口重定向到HTTPS；在TLS确认可用后才启用HSTS。更改上传上限须同步代理与API；Range/206/416和Content-Range不能被代理抹掉；不可忽略后端no-store。直达API路径应由代理补充X-Frame-Options DENY等站点响应头。上述代理示例尚未在本机运行，正式部署须验证伪造转发头不会改变身份、双IP限流隔离和NAT流量下的阈值。

## V1 上线验收与运行维护

在隔离环境完成：OWNER初始化与保护、学校配置、双账号权限隔离、真实上传→OCR/提取→审核→下载、PDF Range/选区/标注、搜索/Star、真实模型索引、个人Provider生成与停止、Citation点击、备份恢复。支付保持关闭；Sandbox只在独立测试环境验收。

持续观察磁盘/对象容量、数据库连接/慢查询、处理与Embedding队列长度/最老任务、失败率、API错误和限流；不收集用户Key或完整私人上下文。Redis故障会使受限入口安全失败，数据库任务仍保留。过期任务通过后台按规则重试。

本机已完成原生PostgreSQL/pgvector、本地模型和自动化回归；Docker、真实Redis/MinIO/Tesseract、浏览器和真实Provider联调仍未完成，不能把代码测试结果当作生产部署已验收。

## 历史升级注意事项

默认 Compose 部署 PostgreSQL、Redis、私有 MinIO、一次性存储初始化、迁移、API、Worker 和 Web。
使用 README 的启动及 OWNER 初始化步骤；生产设置 HTTPS、精确 PUBLIC_ORIGIN 和 COOKIE_SECURE=true。

## 从阶段 2 更新

1. 按备份文档备份数据库；阶段 3 启用后还必须备份文件对象。
2. 在既有 `.env` 添加 `.env.example` 的 MinIO / S3 和处理配置，生成独立随机 MINIO_ROOT_PASSWORD 与
   S3_SECRET_KEY，保留原数据库和身份密钥。setup_env.py 不会覆盖已有 `.env`。
3. 执行 `docker compose up -d --build`。迁移任务升级到 `0003_documents`，不修改已有 OWNER 或角色默认授权。
4. 确认 `docker compose ps -a`：migrate 和 storage-init 成功退出，API / Worker 正常运行。
5. OWNER 配置课程并授权上传与审核；上传一份无敏感内容的资料，确认处理、审核和下载闭环。

已有资料时禁止 downgrade：此迁移拒绝删除非空资料表。出现问题应前向修复或按已验证备份恢复。

## 存储

MinIO 管理凭证仅进入 MinIO 和 storage-init，API / Worker 使用独立桶范围账号；初始化关闭桶匿名访问。
原生开发使用 S3_ENDPOINT；Compose 使用 S3_INTERNAL_ENDPOINT（默认 http://minio:9000），两者避免宿主机与
容器地址混淆。默认存储不开放公网，compose.dev.yaml 只把管理和 S3 端口绑定在本机。

外部 S3-compatible 服务使用同一 S3Storage 接口；配置端点、region、bucket 和访问凭证，并通过 Compose
override 移除 API / Worker 的 storage-init 依赖、停止不需要的内置 MinIO 服务。部署者需事先创建私有桶、
授予 GetObject / PutObject / DeleteObject / ListBucket，确保可用 CopyObject；不能把桶设为匿名公开。
生产将 MINIO_IMAGE、MINIO_MC_IMAGE 和其他镜像固定到实际验证的版本或 digest。

## Worker 与限制

Docker 后端镜像包含 Tesseract 中文简体和英文语言包。原生 Python 开发需自行安装 Tesseract 并放入 PATH；
可按资料语言配置 OCR_LANGUAGES，缺少语言包会记录明确失败状态。

默认单文件 100 MiB、上传 900 秒、处理 300 秒、最多 5 次尝试、500 页/章节、提取 200 万字符，单页 OCR
60 秒。另有限制 ZIP 解压体积/压缩比、图片像素、工作表/单元格数量。根据实际课程资料调整配置；不要无限放大。
Worker 可以水平增加少量副本，数据库领取锁避免重复提交结果；V1 默认一个 Worker。
反向代理需支持 PUT 原始文件、至少相同上传大小、合理上传/响应时限，避免将大请求缓冲到应用内存。

普通 HTTP 只完成有限大小的传输与入队；解析、OCR、分块均由 Worker 子进程处理。
Redis 中断不会丢失数据库任务，但现有认证限流在 Redis 不可用时仍会安全拒绝登录/注册。

## 清理与运行验收

不要为 uploads/ 设置自动过期：失败资料可能依赖原件重试。物理清理需对照 documents.object_key 和任务状态，
排除所有仍引用的对象，并保留足够恢复窗口；本阶段未提供自动清理任务。撤下资料不自动销毁文件。
磁盘容量、FAILED 数量、最长排队时间、Worker 健康与备份均需部署者监测。

本地当前没有 Docker、真实 MinIO、Redis 或 Tesseract运行条件；相关真实集成检查已配置 CI，但未在本机执行。
正式上线前必须跑完 Compose 初始化和真实文件/OCR流程，确认存储私有策略和备份恢复。

## 阶段 4 更新

备份 PostgreSQL 后升级代码并运行迁移到 0004_search_stars。迁移账号需能在 public schema 安装 PostgreSQL
随附的 pg_trgm 扩展；应用运行账号不安装扩展。使用托管数据库时应预先确认该扩展在 public schema 可用。
此阶段无新外部服务或环境变量。

迁移增加生成列和 GIN 索引，会自动为已有 Metadata 和分块建立搜索数据，不需要重新上传或 OCR。
索引构建会持有表锁并占用额外磁盘空间，已有较多资料时安排维护窗口，并备份后预估索引空间。
已有 Star 或 Keywords 时迁移拒绝破坏性降级；采用前向修复或备份恢复。不会删除共享 pg_trgm 扩展。

升级后验证：中文/英文 Metadata 与正文查询、课程重命名后的结果、单校展示范围、Star/Unstar、默认相关性排序、
旧 PDF 页码定位和个人收藏。搜索索引与 Star 均存 PostgreSQL，既有数据库备份流程同时覆盖；对象存储备份仍必需。
## 阶段 5 更新

备份 PostgreSQL 后，用既有 migrate 服务升级到 `0005_reader`，再重建并启动 API / Web。
新增 reading_entries 包含私人笔记，既有全库备份会包含它；恢复测试应覆盖笔记归属和版本。
非空 reading_entries 禁止自动降级，不要为了回退应用直接清空私人记录。

前端新增固定版本 pdfjs-dist 6.3.289，继续使用 Node 24。`npm run dev` / `npm run build` 自动准备
PDF worker、字体、CMap、WASM 与许可证。自定义打包流程必须运行 `node scripts/prepare-pdf.mjs`
并发布 `public/pdfjs`；不要只复制 `.next/static`。仓库 Dockerfile 已复制 public。
更新版本后同时部署应用与对应版本的静态资源，避免旧页面 worker 与代码版本不一致。
无需新增环境变量；无需公共 AI Key。生产站点继续使用 HTTPS，剪贴板依赖安全上下文。

反向代理需要转发 Range 请求头及 206/416、Accept-Ranges、Content-Range、Content-Length 响应，
避免对 PDF 重编码、压缩或去掉长度；不得对带会话文件/私人记录忽略 no-store 缓存。
保持 S3 bucket 私有。若自定义 CSP，需要允许本站 PDF worker 和站点提供的 WASM 字体资源。

自动检查增加 `npm run test:reader`、`npm run check:reader-performance`。
上线前补做浏览器验收：普通/旋转/中文/扫描 PDF、跨页跳转、文字选择及缩放后高亮、
双账号与 OWNER 隔离、多标签页版本冲突、慢网络与 Range、移动端，以及 500 页图像 PDF。
本会话未完成浏览器验收、真实 MinIO / Redis / Tesseract 集成或 Docker 实机验证。
## 阶段 6 更新

备份 PostgreSQL 后升级到 `0006_byok` 并重建 API / Web 镜像。没有新服务；新增运行依赖 cryptography 46.0.7、HTTPX 0.28.1 及对应锁定依赖。
配置 AI_ENCRYPTION_KEY 为64位小写十六进制随机密钥；它用于静态加密，不是任何厂商的 API Key。
全新部署运行 setup_env.py 自动创建；已有 .env 可运行 `python scripts/setup_ai_key.py`，脚本只添加未设置的密钥，拒绝覆盖已有值，不打印值。
当前工作区未发现 .env，本阶段没有创建正式运行配置或写入任何学生真实 Key。

AI_ENCRYPTION_KEY 为空时服务仍启动，非 AI 功能可用；AI 凭证保存/解密返回明确提示。
所有 API 副本必须使用相同加密密钥，独立于 SECRET_KEY；运行时保护环境变量与主机权限，不把它放进 NEXT_PUBLIC_*、Git 或日志。
数据库备份和加密密钥需分开安全备份；恢复时两者必须匹配。直接换主密钥会使既有凭证无法解密。
本阶段没有自动主密钥轮换工具。若需轮换，先在维护窗口设计经验证的逐条重加密/恢复流程，或让用户重新填写 Key。
删除配置会清除在线数据库行，但历史备份仍可能保存密文；按备份保留策略处置。

AI_TIMEOUT_SECONDS 默认90、可配置5–180秒。代理需允许 SSE 长连接、禁用流式缓存/缓冲，并保留 no-store。
客户端停止只关闭本平台连接，不能保证服务商未生成部分内容或不计费。测试连接也会发送短消息。
本阶段仅允许公共 HTTPS / 443，自定义证书、HTTP localhost、企业内网和 Local Model 尚未开放；不读取环境代理或忽略 TLS 验证。
部署防火墙仍建议限制运行容器访问内部基础设施；不要将用户指定 URL 绕过 Gateway 的地址验证。

OWNER 进入 /admin/ai 管理允许列表，学生进入 /me/ai 配置个人 Key。模型 ID 需按自己的服务商账号填写；不自动假定某一最新模型。
OpenAI / Gemini / OpenAI-Compatible 提供 embedding 调用入口，需要单独指定实际支持的 embedding_model；兼容服务的具体支持情况由服务商决定。
正式上线前，用受控测试账号完成真实服务商联调、浏览器流式/取消测试和已有 Redis/MinIO/OCR 集成验收。

## 阶段 7 更新

备份数据库后，通过现有 migrate 服务升级到 `0007_ai_reading`，随后重建 API/Web。没有新增环境变量或外部服务。
必须先迁移再启动新代码；新表 `ai_conversations` / `ai_reading_turns` 仅授予 campus_app 必需的 CRUD 权限。
非空对话表禁止自动降级，避免丢失私人历史。迁移升级、空库降级和结构差异检查已在独立 PostgreSQL 测试库执行。

维持阶段6的 SSE 无缓存/无缓冲及超时配置；代理断连会触发取消和部分回答保存。
进程异常退出的消息在期限届满后的历史读取/新建时恢复为失败，用户可以手动重试，不会后台自动扣费重发。
输入预算采用保守估算，当前请求最小预算8192；应选择能够容纳预算的模型，服务商拒绝会作为安全错误返回。
新增历史包含用户问题及资料片段，应纳入访问控制和备份保留政策；不要把测试/生产数据库 dump 公开为资料库内容。
上线前仍需真实服务商测试和浏览器操作验收：选区四种操作、章节范围、历史恢复、模型切换、停止/断网、不同用户及 OWNER 隔离。


## 阶段 8 更新

PostgreSQL 主版本仍是18；Compose 镜像改为 `pgvector/pgvector:0.8.2-pg18`。先备份，再在维护窗口停止 API/Worker、重建 PostgreSQL 容器并运行 migrate。不得把此步骤当作跨 PostgreSQL 主版本迁移；旧卷必须与18兼容，不删除数据库卷。

```bash
docker compose stop api worker
docker compose build
docker compose up -d postgres redis minio
docker compose run --rm migrate
```

管理员显式准备模型（不需要厂商 API Key，需能访问 Hugging Face 官方下载地址）：

```bash
docker compose run --rm --no-deps --user root -v ./scripts:/tools:ro -v ./models:/models migrate python /tools/prepare_embedding_model.py --destination /models/bge-small-zh-v1.5
docker compose up -d --build
```

也可在安装了锁定后端依赖的 Python3.12 环境运行 `python scripts/prepare_embedding_model.py`。脚本固定 Qdrant/bge-small-zh-v1.5 的 revision `46fbe35fd4374a00fee7de77dfddaeb6dd6a2c59`，生成 SHA256 manifest；部署时保留完整目录。该 ONNX 资产约95MB。模型说明和授权见 [固定版本模型卡](https://huggingface.co/Qdrant/bge-small-zh-v1.5/tree/46fbe35fd4374a00fee7de77dfddaeb6dd6a2c59)。网络受限时可在可联网机器准备同一目录后复制；不要在 HTTP 请求内执行下载。

API/Worker 均以只读方式挂载 ./models；本机运行设置 `EMBEDDING_MODEL_DIR` 为绝对路径。`EMBEDDING_THREADS=2` 控制本地推理线程，`SEMANTIC_MIN_SCORE=0.5` 控制最低余弦相似度。模型以中文为主，调整阈值前使用校内真实资料评估召回与误召回。

模型未准备不影响普通资料功能，但语义/RAG 返回503；准备模型后重启 API/Worker，旧资料自动补建。索引队列是 PostgreSQL 事实来源，不依赖 Redis 保存任务；Redis 用于限流/现有解析唤醒。API 与 Worker 必须使用相同模型目录，切换资产要同时重启，重建期间旧空间向量不会混入结果。

审核员可通过 GET /api/v1/admin/embeddings 查看状态，用 POST /api/v1/admin/embeddings/{document_id}/retry 重试失败任务（携带登录 Session/CSRF）。失败错误码不会包含文档正文、密钥或模型堆栈。不存在“公共 AI Key”设置；最终回答始终由学生的启用配置发送。

SSE 代理超时须覆盖 AI_TIMEOUT_SECONDS。整库结果需等模型回答和引用校验完成后显示，期间可停止。生产上线前需真实 Provider、浏览器 Citation 点击、高亮和容量测试。本地已验证原生 PostgreSQL18.4/pgvector0.8.2 和固定中文模型，不代表 Docker 容器全栈已在本机运行。
