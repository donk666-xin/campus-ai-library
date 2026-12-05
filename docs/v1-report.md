# Campus AI Library V1 收尾报告

验收日期：2026-10-19。范围为既有阶段1–8之上的打赏抽象与沙箱、管理后台补齐、安全/性能检查、MIT和开源部署文档。保持原定技术路线；未接入真实支付，未开展V2。

代码与本机可运行的自动化检查已完成。真实容器全栈、浏览器交互、外部AI服务和生产备份演练尚未验收，详见已知问题；本报告不宣称项目已经完成公网生产验收。

## V1 Feature List

| 模块 | 实现与边界 |
| --- | --- |
| 用户 | 注册/登录/退出、数据库Session、Profile、状态管理；未实现邮件验证/找回/MFA |
| OWNER与权限 | 唯一OWNER、ADMIN/USER、RBAC+Permission+个人覆盖；API与数据库双重保护；追加审计 |
| 校园组织 | School→College→Major；Course与同校多个Major关联；单校模式；九种可扩展资料类型 |
| 资料 | PDF/DOCX/PPTX/XLSX/TXT/Markdown/常见图片；简单上传、进度、Metadata、验证、Hash去重、私有对象存储 |
| 处理/审核 | 独立Worker、深度验证、解析/必要时OCR、Section/Chunk、状态/失败阶段/重试；预览/审核/编辑；仅发布资料公开 |
| 全文搜索 | 标题/课程/Tags/Keywords/简介/提取正文；五类筛选；Relevance/Stars/Newest；SearchService与RankingService |
| Star | 唯一关联、幂等Star/Unstar、私人收藏、热门/最多Star/近30天热门；不设付费排名 |
| Reader | PDF单页画布、页码/跳页/缩放/目录/查找/文本选区；Highlight/Annotation/Note；统一Location定位 |
| BYOK | OpenAI/Anthropic/Gemini/DeepSeek/OpenAI-Compatible；Gateway/Adapter、加密、个人隔离、白名单；Local Model仅扩展点 |
| AI Reader | 选区/页/指定章节页段/资料；解释/提问/总结/翻译；流式、停止/重试/重生成/换模型、预算、私人历史 |
| Research | 固定本地中文Embedding、pgvector、全文+向量混合检索、整库上下文；个人BYOK生成；证据不足提示与Citation校验 |
| 自愿打赏 | 开关、订单、六状态、Provider抽象、签名/重放/幂等/金额币种检查、审计；仅Sandbox，无真实资金 |
| 管理后台 | Users/Roles/Permissions/上传权限/Resources/Reviews/分类/AI Allowlist/解析与索引Jobs/Tips订单/Audit/站点设置 |
| 开源运维 | MIT、配置化品牌与学校、环境模板、Compose、CI、开发/生产/迁移/备份恢复/BYOK/安全指南 |

AI“查找相关资料”沿用普通搜索入口；整库语义研究在独立Research页面和整库范围开放。Office文件提供提取文本与下载，不宣称实现完整Office版式阅读器。

## Architecture / ER / API / Permission Matrix

[架构与ER图](architecture.md) 包含工程目录、服务关系和数据约束；[API契约](api.md) 列出全部模块；[权限矩阵](permissions.md) 说明默认角色、控制面与对象隔离。

核心链路：Next.js → FastAPI → PostgreSQL/pgvector、Redis与私有S3；独立Worker负责解析/OCR/Embedding；个人AI经Gateway出站；打赏经TipService与PaymentProvider，和阅读/下载/Star/排名没有付费依赖。

新增迁移 `0009_v1_completion`：

- `tip_preferences`：用户是否接受自愿感谢。
- `tip_orders`：付款人、受益人、资料、整数金额/币种、Provider/交易号、状态、时间和幂等键。
- `payment_events`：已验证事件与载荷Hash；唯一事件防重复记账。
- `sandbox_payments`：独立的模拟Provider状态与版本。
- `site_settings`：站点名称、简介、主题色、注册开关、规范化Logo。
- 新增 `tip.manage`，OWNER默认拥有，可显式委派；ADMIN默认不新增权限。
- 新增订单查询与Embedding任务状态索引；非空订单/设置禁止破坏性降级。

新增API覆盖资料打赏可用性、本人偏好、个人订单/查询/模拟、签名Webhook、后台订单/查询、系统设置/Logo与处理任务列表。新增页面 `/me/tips`、`/admin/tips`、`/admin/settings`、`/admin/jobs`；资料详情集成自愿入口。

## 修改文件范围

| 路径 | 变化 |
| --- | --- |
| apps/api/app/tips/ | models、schemas、Provider、TipService与API |
| apps/api/app/platform.py | 品牌/注册/Logo配置及任务后台 |
| apps/api/app/config.py、db.py、main.py、api.py、permissions.py | 支付配置、连接池、路由/签名回调边界、站点设置和权限注册 |
| apps/api/app/research/models.py、retrieval.py | 任务状态索引、保持HNSW兼容的距离排序 |
| apps/api/migrations/env.py、versions/0009_v1_completion.py | 新表注册、升级与安全回退 |
| apps/api/tests/test_tips_platform.py、test_v1_concurrency.py | 支付、隔离、安全、品牌和真实事务并发 |
| apps/web/src/components/tips.tsx、resource-detail.tsx、auth-provider.tsx、site-shell.tsx | 打赏入口/订单卡、品牌与管理导航 |
| apps/web/src/app/me/、admin/；src/lib/tips.ts | 个人打赏、后台页面和整数金额处理 |
| apps/web/tests/payments.test.mjs、package.json | 前端金额与订单显示测试 |
| .env.example、compose.yaml、scripts/setup_env.py | 安全默认值、独立支付秘密、连接池参数 |
| scripts/check_deployment.py、.github/workflows/ci.yml、.gitattributes | Compose健康检查、CI、跨平台LF脚本 |
| LICENSE、README、SECURITY、docs/ | MIT与完整V1文档 |

未删除既有正常模块；未提交/推送/发布仓库，也未创建真实商户或使用学生Key。

## 测试结果

本地环境：Windows、Python3.12、Node24、原生PostgreSQL18.4/pgvector0.8.2；固定中文ONNX模型已准备。以下记录来自本次实际运行：

| 检查 | 结果 |
| --- | --- |
| 全量Backend / Integration / Permission / Upload / Search / Star / Reader / BYOK / RAG / Citation / Payment | **310 passed，3 skipped，123.09秒** |
| 新增支付/平台测试 | 24通过，已包含在310项内 |
| 新增真实事务并发测试 | 2通过，已包含在310项内 |
| Frontend Reader / AI / Payments | **6 + 6 + 3 = 15通过** |
| Backend mypy | 64个源码文件无问题 |
| Ruff lint / format | 通过 |
| Frontend TypeScript / ESLint | 通过 |
| Next.js Production Build | 通过，新增管理/个人打赏页面均打包 |
| Migration Check | 升级、结构漂移检查、空库降至base、重新升级通过；head 0009 |
| 真实本地Embedding与pgvector | 全量回归已启用实际模型路径；最终LLM仍为测试替身 |
| Docker Compose build/up / 新健康检查 / 远端CI | 本机未执行；CI配置已补充 |

3项跳过分别是：真实S3适配器（无TEST_S3_ENDPOINT）、真实Tesseract OCR（工具不可用）、真实Redis（无TEST_REDIS_URL）。这些服务在CI已配置，但未观察到本次远端CI结果。后端有Starlette TestClient依赖弃用提示；Node直接执行TS测试有模块类型推断警告，均未导致失败，不为消除提示而随意升级核心依赖。

支付安全测试覆盖：金额类型/边界/额外字段、收款人派生、私有资料不可下单、IDOR、自打赏、关闭偏好、签名错误、过期/未来重放、重复事件、同事件不同内容、金额/币种/交易号不符、终态与退款、审计失败回滚、CSRF、限流、生产禁止Sandbox。并发使用独立连接，验证6次同键创建只有1单、6次相同回调只有1事件。

## Security Report

完整检查表见 [安全指南](security.md)。原有OWNER保护、用户AI Key隔离、私人笔记/标注、认证/权限、文件验证、SQL绑定、CSRF和出站SSRF防线均纳入回归。本阶段新增支付事件核验和规范化Logo验证，注册开关与品牌只由OWNER修改。

支付默认关闭；仅可信Provider回调/查询能更改业务支付状态。学生可控制的模拟按钮只在非生产Sandbox运行，显式标记无真实资金。管理员没有任意“设为已支付”的API。支付不授予任何资料访问权或排名。

尚未完成独立渗透测试、在线依赖漏洞扫描、真实外部服务联调；前端没有完整nonce CSP。公开全文搜索/Webhook依赖可信入口补充IP限流；生产必须核实代理来源和转发头，不能让全站错误共享一个认证IP配额。主机/数据库管理员及主密钥持有者仍有底层访问能力，不属于API隔离所阻止的普通用户访问。

## Performance Report

| 检查 | 实测 / 设计约束 |
| --- | --- |
| 大PDF | Node/PDF.js生成500页文本PDF，顺序抽样1/250/500/2/499页；加载94ms，各页114–165ms，总738ms |
| 画布 | 活跃画布1个，最大4,362,336像素，约16.6MiB；不是500页同时挂载DOM |
| 并发上传 | 6个同时初始化请求：5成功、1因配额429；同上传同时传二进制：1接受、1冲突 |
| Worker | 6个独立连接认领同任务只有1个lease；TXT处理完成且进入待审核 |
| Star / 排名 | 全量回归包含重复/并发Star与相关性排序；无独立计数器漂移，支付不参与排名 |
| 数据库索引 | 已有全文/trigram GIN、向量cosine HNSW、Star/任务索引；新增订单关联/时间和Embedding状态索引 |
| pgvector查询 | 距离排序移除多余次级排序，保留索引可用形式；实际计划与召回需在真实数据分布测量 |
| 分页 | 新订单/任务端点最大100项，界面20项；现有目录与资源分页；深offset仍有代价 |
| 连接池 | 每进程5+5、等待10秒、pre-ping；不是每部署共享10连接 |
| 缓存 | 私人API no-store；本地模型进程内复用；PDF资产版本路径；站点元数据查询不加载Logo二进制 |
| 队列 | DB持久任务、SKIP LOCKED、租约、失败重试；Redis唤醒丢失不丢任务；解析不阻塞HTTP |

数值为本机单次测试，不代表生产SLA、QPS或数千人并发能力。尚未进行大量图像/扫描PDF、浏览器内存/帧率、万份文档全文/向量压测、真实网络S3吞吐及恢复演练。全局权限写锁仍是写吞吐边界；仅在真实负载证明需要时再拆分，不引入超大规模基础设施。

## Deployment Guide

可复现路径：clone仓库 → `python scripts/setup_env.py` → `docker compose up -d --build` → 交互式OWNER初始化 → 后台配置学校和权限 → 上传/审核。语义功能另准备固定本地模型；生成式AI由用户填写自己的Key；支付默认禁用。

入口：[README](../README.md)、[开发](development.md)、[生产部署](deployment.md)、[数据库迁移](migrations.md)、[备份/恢复](backup-restore.md)、[AI BYOK](ai-byok.md)、[支付沙箱](payments.md)。采用MIT；资料、模型、依赖许可独立处理。旧版PowerShell备份改用容器文件+compose cp，避免二进制重定向损坏。

## Known Issues / 上线前待验收

1. 本地无Docker/真实Redis/MinIO/Tesseract验证，3项集成跳过；新增CI Compose检查尚未运行。必须在具备环境的主机验收。
2. 浏览器功能/移动端/可访问性、真实Provider流式与停止、Citation点击高亮仍需实机验收。单元测试不能替代这些操作。
3. 大扫描PDF、中文复杂版式、页内选区、OCR坐标和中文短词召回存在质量边界；DOCX不制造页码，当前章节由用户指定页段。
4. RAG校验真实出处和逐字片段，不能证明答案所有推论正确；模型提示注入/错误回答仍可能发生。
5. 未接入真实支付，是按用户要求保留；没有真实退款、提现、结算。沙箱不能用于收款。
6. 未提供邮件验证、找回密码、MFA、自动主密钥轮换、对象垃圾回收和完整nonce CSP；需结合实际部署后续决策。
7. MinIO/mc默认latest须在生产固定；需执行在线依赖漏洞检查和完整备份恢复演练；跨PG主版本升级不在本轮范围。
8. 数据库管理账号、服务器/备份管理员是信任边界；应用私人数据并非端到端加密。生产可信IP链与入口限流须按目标网络配置。

## Future V2 Recommendations（仅建议，未实施）

先完成上述V1上线验收与校内小规模试用，再按反馈决定：真实支付Provider和对账、邮件/MFA/恢复流程、更好的OCR/章节与中文召回、无障碍和移动端优化、密钥轮换与对象生命周期、基于实际查询计划的索引/锁粒度优化。维持免费、BYOK和简单搜索，不自行加入题库、复杂社交或推荐系统。

本阶段到此停止，等待后续明确指令。
