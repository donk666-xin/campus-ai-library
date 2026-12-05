# V1 架构与数据库 ER 概览

采用模块化单体和独立 Worker。PostgreSQL 是业务与任务事实来源；普通大学规模不引入 Kubernetes、微服务、Kafka 或独立搜索集群。

```mermaid
flowchart LR
    Browser[浏览器 / PDF.js] --> Web[Next.js 同源代理]
    Web --> API[FastAPI 模块化单体]
    API --> PG[(PostgreSQL / pgvector)]
    API --> Redis[(Redis 限流 / 唤醒)]
    API --> S3[(私有 S3 / MinIO)]
    Worker[独立 Worker / 解析子进程] --> PG
    Worker --> S3
    Worker --> Model[本地固定版 Embedding]
    API --> Model
    API --> Gateway[AI Gateway / Provider Adapter]
    Gateway --> BYOK[学生自己的 AI Provider]
    API --> Tips[TipService / PaymentProvider]
    Tips --> Sandbox[仅非生产 Sandbox]
```

## 工程目录

```text
apps/api/app/
  api.py, dependencies.py, permissions.py, security.py
  models.py, config.py, db.py, audit.py, platform.py
  taxonomy/       学校、学院、专业、课程、资料类型
  documents/      上传、验证、私有存储、解析、OCR、Worker
  search/         SearchService、RankingService、全文、Star
  reader/         Location、私人标注与笔记
  ai/             BYOK、加密、Gateway、Adapter、安全网络请求
  ai_reading/     Context Builder、预算、流式对话与历史
  research/       本地 Embedding、混合检索、RAG、Citation
  tips/           订单、状态机、签名事件、支付适配器
apps/api/migrations/versions/  0001–0009
apps/api/tests/               PostgreSQL / 单元 / 安全 / 并发测试
apps/web/src/app/             学生和管理页面
apps/web/src/components/      阅读器、AI、资料和管理组件
apps/web/src/lib/             API、位置、流式协议、金额处理
apps/web/tests/               Reader / AI / 金额测试
scripts/                     环境生成、模型准备、迁移和部署检查
infra/                       PostgreSQL 运行账号、MinIO 桶初始化
docs/                        运维、权限、接口、阶段报告
```

## 数据关系

```mermaid
erDiagram
    User ||--o{ UserRole : has
    Role ||--o{ UserRole : assigned
    Role ||--o{ RolePermission : grants
    Permission ||--o{ RolePermission : registered
    User ||--o{ UserPermission : overrides
    User ||--o| SystemIdentity : unique_owner
    User ||--o{ Session : authenticates
    School ||--o{ College : contains
    College ||--o{ Major : contains
    School ||--o{ Course : owns
    Major ||--o{ CourseMajor : studies
    Course ||--o{ CourseMajor : serves
    Course ||--o{ Document : contains
    ResourceType ||--o{ Document : classifies
    User ||--o{ Document : uploads
    Document ||--o{ ProcessingJob : processes
    Document ||--o{ DocumentSection : structures
    DocumentSection ||--o{ DocumentChunk : chunks
    DocumentChunk ||--o| ChunkEmbedding : encodes
    Document ||--o| EmbeddingJob : indexes
    User ||--o{ DocumentStar : bookmarks
    Document ||--o{ DocumentStar : receives
    User ||--o{ ReadingEntry : privately_owns
    Document ||--o{ ReadingEntry : locates
    User ||--o{ AIConfiguration : owns_credential
    User ||--o{ Conversation : privately_owns
    Conversation ||--o{ ReadingTurn : contains
    Document o|--o{ Conversation : optional_context
    User ||--o| TipPreference : opts_in
    User ||--o{ TipOrder : pays_or_receives
    Document ||--o{ TipOrder : thanks
    TipOrder ||--o{ PaymentEvent : verified_events
    TipOrder ||--o| SandboxPayment : simulated_provider
```

ER 使用领域名；实际表名由 Alembic 管理。另有 `audit_logs`（只追加）、`catalog_settings`（单校范围）、`site_settings`（名称/Logo/主题色/注册开关）、`ai_provider_policies`（允许列表）。

| 表组 | 核心约束 |
| --- | --- |
| 身份/权限 | OWNER 单行身份、不可分配；触发器拒绝删除/禁用/降权/替换；权限目录由迁移维护 |
| 分类 | 同校课程与专业多对多；复合外键阻止跨校关联；被引用分类不物理删除 |
| 资料/任务 | SHA256 去重；对象 Key 由服务器生成；状态和任务一起提交；lease_token 防止旧任务覆盖 |
| 搜索/Star | 生成全文列、GIN 与 trigram；Star 主键 `(user_id, document_id)`，计数来自关联行 |
| 阅读/AI | 归属来自会话；记录版本防止覆盖；凭证 AES-256-GCM；每对话至多一个待生成/运行消息 |
| 向量 | `vector(512)` + cosine HNSW；模型指纹匹配；索引 READY 后参与检索 |
| 打赏 | 整数最小币种单位；付款人+幂等键、Provider+交易号、Provider+事件号分别唯一；无访问授权关系 |

## 认证与隔离

随机 256-bit Session Token 仅通过 HttpOnly / SameSite=Lax Cookie 保存；数据库只存摘要，可撤销。Argon2id 哈希密码。已认证写请求验证精确 Origin 和会话绑定 CSRF，支付签名回调是精确路径的例外。

有效权限来自实时数据库角色授权与个人覆盖，显式拒绝优先。OWNER 的四项控制面权限不可委派。私人笔记、标注、AI 配置和对话始终按当前用户过滤，OWNER 没有后台绕过接口。服务器管理员和数据库管理账号在运维信任边界内，不宣称端到端加密。

同步 SQLAlchemy 每请求短事务；权限变更和已认证写操作用事务 advisory lock 防止并发越权。二进制上传传输和外部 AI I/O 不占用全局权限锁。数据库运行账号 `campus_app` 与迁移/初始化账号分离；审计变更同事务，失败回滚。

## 上传与 Worker

JSON 初始化 → 有界原始字节流上传 → Hash/初步验证 → 私有隔离对象 → 持久任务 → 深度验证/正式存储 → Parse/OCR → Section/Chunk → READY → PENDING_REVIEW → 审核发布。READY 不是公开状态。失败保留错误码与阶段，可按次数限制重试。

Worker 使用 `FOR UPDATE SKIP LOCKED`、租约和独立解析子进程；限制时间、页数、字符、解压量和像素。Redis 仅用于唤醒，丢失消息不会丢任务。原件保留支持重试，不按上传前缀自动删除对象。

## 搜索、阅读与 AI

`SearchService.search` 普通检索；`SearchService.retrieve` 语义/混合检索；`RankingService` 当前使用简单排序。普通查询相关性优先，Star 仅作同相关性下的质量信号；主动选择 Stars 时才按收藏数排序。打赏不参与任何排序。

全文使用 PostgreSQL `simple`、GIN、转义子串及 trigram；中文短词不等于完整中文分词。语义检索使用固定中文模型与 pgvector，最多 60 个向量候选、60 个文字候选，以 RRF 合并、每资料最多 3 块。HNSW 排序只保留距离运算符，实际执行计划由数据量和过滤条件决定。

PDF.js 只挂载当前页 Canvas/TextLayer，页码/目录列表窗口化、限制像素、支持文件 Range。统一 Location 包含 `document_id/page_number/chunk_id/text_range/location`，区分 UTF16 / codepoint 和归一化矩形；DOCX 无可靠物理页码时返回 null。

Context Builder 对选区、页、指定章节页段、资料取有限文本，使用保守 Token 预算和截断。历史按用户+资料保存，支持停止、重试、重新生成和换个人模型。整库上下文只检索最多 8 块。

AI Gateway 统一五类厂商协议；DNS 验证并固定目标 IP，公共 HTTPS、TLS、禁止重定向/环境代理；日志不返回上游密钥/原始异常。RAG 要求本次检索证据编号和逐字引文，服务端生成实际 Citation，校验后才展示答案。无证据不请求模型。引用存在性验证不能证明模型结论一定被证据支持，仍需用户核对。

## 支付与设置

`TipService` 只处理自愿感谢订单；`PaymentProvider` 定义创建、签名核验、服务端查询。V1 仅实现非生产 Sandbox，模拟账本与业务订单分开。未来真实 Provider 接入需额外设计远程超时、对账、退款调用和收款人配置，不可把模拟接口视为真实收款。

事件行锁+唯一索引保证重复/并发回调一致性；金额、币种、订单和交易号核对后转移状态，审计失败整个事务回滚。Logo 验证后重新编码为 PNG；站点元数据查询不读取 Logo 大字段。

## 部署与容量

Docker Compose 包含 Web/API/Worker/PostgreSQL/Redis/MinIO 及一次性迁移、存储初始化。连接池默认每进程 5+5，溢出等待 10 秒；扩进程前计算总数据库连接数。用户数据响应 no-store，避免跨用户缓存泄漏；静态 PDF.js 资产使用版本路径，本地模型在进程内复用。详细边界与实测见 [V1 报告](v1-report.md)。
