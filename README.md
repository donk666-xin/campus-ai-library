# Campus AI Library

[English](README.en.md) · [架构](docs/architecture.md) · [开发与测试](docs/development.md)

面向高校学生的免费、开源、协作式 AI 学习资料平台。搜索资料、在线阅读、Star 收藏、分享资料，并使用自己的 AI API Key 理解资料。

代码采用 [MIT License](LICENSE)。资料搜索、阅读、下载、Star 始终免费；自愿打赏不影响访问权限和排名。上传资料、第三方依赖和模型的授权分别遵守各自许可，不因项目使用 MIT 而自动改变。

V1 已实现用户与权限、校园分类、上传审核、搜索与 Star、PDF 阅读、私人笔记、BYOK、AI 阅读助手、语义检索和带来源校验的 RAG，以及打赏沙箱和管理后台。本地验证与待验收边界见 [V1 报告](docs/v1-report.md)。本仓库尚未接入真实支付服务。

## 快速启动

需要 Git、Python 3（仅生成配置）和 Docker Engine / Docker Compose v2。先 clone 本仓库并进入项目根目录：

```bash
python scripts/setup_env.py
docker compose up -d --build
docker compose run --rm migrate python -m app.bootstrap --email owner@example.edu --name OWNER
```

`setup_env.py` 生成独立随机密钥，不打印密钥、不覆盖已有 `.env`。也可按 [.env.example](.env.example) 手动配置，必须替换所有占位值。OWNER 命令交互读取两次密码，不能创建第二 OWNER。首次拉取镜像、安装依赖需要网络；初始化前普通注册返回 503。

打开 <http://localhost:3000>，以 OWNER 登录：

1. 在「系统设置」配置名称、Logo、主题色、简介及注册开关。
2. 在「校园资料分类」创建学校、学院、专业、课程；课程可关联同校多个专业。单校部署可选择默认学校并隐藏学校层。
3. 九种默认资料类型已初始化，可以扩展、排序、停用；未预置任何大学。
4. 在「用户管理」授予 `document.upload`；按需委派分类、审核和资料管理权限。ADMIN 身份不会自动获得上传或审核权限。
5. 上传资料，等待 Worker 处理，再由审核员预览并发布。只有已发布且当前可见的资料进入公开资料库。

语义检索需要管理员提前准备本地中文模型。容器方式（仓库根目录执行）：

```bash
docker compose run --rm --no-deps --user root -v ./scripts:/tools:ro -v ./models:/models migrate python /tools/prepare_embedding_model.py --destination /models/bge-small-zh-v1.5
docker compose restart api worker
```

需要访问 Hugging Face；网络受限时可在另一台机器准备后复制完整 `models/bge-small-zh-v1.5` 目录。固定版本和校验方式见 [部署说明](docs/deployment.md#阶段-8-更新)。未准备模型时普通全文搜索、下载和阅读照常可用。

学生在「AI 设置」填写自己的 Provider、Endpoint、Key 和模型。没有个人 Key 也能使用所有非 AI 能力；语义搜索用本地 Embedding，不消耗个人 Key。AI 阅读和 Research 的最终生成使用个人 BYOK。详见 [AI BYOK 指南](docs/ai-byok.md)。

## 核心能力

| 领域 | V1 能力 |
| --- | --- |
| 用户与权限 | 注册、登录、退出、Profile；唯一 OWNER；ADMIN / USER；后端 RBAC + 用户权限覆盖；追加式审计 |
| 组织与资料 | 学校、学院、专业、课程、可配置资料类型；PDF / Office / TXT / Markdown / 图片；校验、去重、私有存储、异步解析/OCR、重试、审核 |
| 搜索与收藏 | PostgreSQL 全文、五类筛选、相关性/Star/最新排序、热门/最近热门、Starred Resources；无 Elasticsearch |
| 阅读 | PDF.js 单页渲染、缩放/跳页/目录/查找/选区；私人标注与笔记；搜索及引用定位 |
| AI | 五类 Provider Adapter、密钥静态加密、流式阅读助手、预算限制、历史隔离、本地 pgvector 混合检索、RAG 引用校验 |
| 打赏 | 自愿开关、订单与状态机、签名/幂等/防重放、查询核验、审计；仅 Mock/Sandbox，无真实资金 |
| 管理 | 用户、角色、权限、上传授权、分类、资料审核、处理与索引任务、Provider 白名单、订单、审计和站点设置 |

## 部署与维护

- 技术路线：Next.js / TypeScript / Tailwind / shadcn 风格组件，FastAPI / Python，PostgreSQL + pgvector，Redis，S3-compatible / MinIO，Docker Compose。
- 默认只向宿主机回环地址开放 Web 3000 端口；生产需 HTTPS 反向代理。设置 `ENVIRONMENT=production`、正确 `PUBLIC_ORIGIN` 和 `COOKIE_SECURE=true`。
- `PAYMENT_PROVIDER=disabled` 为默认值；仅非生产环境允许 `sandbox`，且需独立 `PAYMENT_WEBHOOK_SECRET`。没有真实收款、提现或退款执行功能。
- `SITE_NAME` / `REGISTRATION_ENABLED` 是初始默认值；后台保存设置后数据库配置优先。学校、课程等均由后台维护。
- 不要提交 `.env`、用户密钥、Cookie、数据库备份或生产日志。独立备份 `AI_ENCRYPTION_KEY`；丢失它将无法解密既有 BYOK 凭证。
- 停止使用 `docker compose down`；**不要使用 `down -v` 删除已有数据卷**。

| 文档 | 内容 |
| --- | --- |
| [架构与 ER](docs/architecture.md) | 目录、服务边界、数据关系、认证、队列、搜索与支付 |
| [权限矩阵](docs/permissions.md) / [API](docs/api.md) | 角色、对象归属、私人数据和接口 |
| [开发指南](docs/development.md) | 本地环境、检查命令、测试隔离、贡献约定 |
| [生产部署](docs/deployment.md) / [迁移指南](docs/migrations.md) | 配置、升级、模型、反向代理和上线检查 |
| [备份与恢复](docs/backup-restore.md) | 数据库、对象、凭证、恢复验证 |
| [BYOK](docs/ai-byok.md) / [打赏](docs/payments.md) | 用户设置、模型调用与沙箱边界 |
| [安全指南](docs/security.md) / [安全报告政策](SECURITY.md) | 已有防线、部署信任边界和问题报告 |
| [V1 验收报告](docs/v1-report.md) | 功能清单、测试、性能、已知问题和后续建议 |

## 开发路线

1. 完成隔离环境中的数据库、Redis、S3、OCR 与浏览器端回归，补充可公开授权的示例资料。
2. 验证更多模型服务的流式响应、中断与引用跳转，记录可复现的兼容性结果。
3. 改善阅读器的键盘操作与移动端体验，按实际部署需求评估账号恢复与对象清理。

## Grok 接入计划

项目已支持配置 OpenAI 兼容的聊天服务。Grok 是首个计划验证的服务，可从现有 OpenAI 兼容配置接入，但当前版本尚未实际调用。首轮用可公开分享的示例 PDF 检查流式输出、取消请求，以及答案是否引用正确页码。 [Grok API documentation](https://docs.grok.com/developers/rest-api-reference/inference/chat-completions).
