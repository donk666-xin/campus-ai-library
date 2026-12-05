# API 契约（V1）

## V1 新增接口

下表路径均以 `/api/v1` 开头。历史模块接口在后续章节；完整机器契约由 `/api/openapi.json` 提供。

| 方法 | 路径 | 权限 / 行为 |
| --- | --- | --- |
| GET | `/documents/{id}/tips` | 当前公开资料的打赏开关与支付模式 |
| GET / PUT | `/users/me/tip-settings` | 仅本人，开启/关闭自愿打赏 |
| POST | `/tips/orders` | document.view；resource_id、amount_minor、currency、idempotency_key |
| GET | `/tips/orders` | 本人，direction=sent/received；limit<=100、offset>=0 |
| GET | `/tips/orders/{id}` | 付款人或收款人；无完整用户信息或任何 Key |
| POST | `/tips/orders/{id}/refresh` | 付款人/收款人，可信 Provider 查询 |
| POST | `/tips/orders/{id}/sandbox` | 付款人，非生产模拟状态；无真实资金 |
| POST | `/payments/webhooks/sandbox` | 签名身份；无浏览器 CSRF；16KiB、时间窗、事件幂等 |
| GET | `/admin/tips/orders` | tip.manage；分页与 status 过滤 |
| POST | `/admin/tips/orders/{id}/refresh` | tip.manage；只能查询 Provider，不能任意改状态 |
| GET / PUT | `/admin/settings` | system.manage；名称、简介、主题色、注册开关 |
| PUT / DELETE | `/admin/settings/logo` | system.manage；有界 Base64 图片上传、重新编码 / 清除 |
| GET | `/site/logo` | 公开规范化 PNG；未配置404 |
| GET | `/admin/processing-jobs` | document.approve；分页与 status 过滤 |

订单列表/任务列表返回 `{items,has_more}`。金额为整数最小币种单位，收款人由资料上传者决定，不接受前端 recipient_id、payer_id 或订单成功状态。详情包含 Provider、交易号、状态和创建/完成时间；Sandbox 明确标记为 true。签名字段与状态机见 [打赏说明](payments.md)。

站点设置在首次保存后覆盖环境初始默认值；只有 OWNER 可修改。Logo 只接受 PNG/JPEG/WebP，不使用用户提供的远程 URL。

## 通用契约与原有接口

所有路径以 `/api/v1` 开头。认证 Cookie 为 HttpOnly；登录和 `/auth/me` 返回浏览器内存使用的 CSRF Token。
浏览器非 GET/HEAD/OPTIONS 请求要求正确 `Origin`；已认证写请求还要求 `X-CSRF-Token`。唯一例外是下述精确路径的签名支付回调。

| 方法 | 路径 | 权限 |
| --- | --- | --- |
| GET | `/health/live` | 公开 |
| GET | `/health/ready` | 公开，仅返回是否就绪 |
| GET | `/site` | 公开名称、简介、主题色、Logo URL、注册状态、支付模式；不含秘密 |
| POST | `/auth/register` | 公开；OWNER 已初始化且开放注册 |
| POST | `/auth/login` | 公开；Redis 限流 |
| GET | `/auth/me` | 登录 |
| POST | `/auth/logout` | 登录 + CSRF |
| PATCH | `/users/me` | 登录 + CSRF |
| GET | `/admin/users` | `user.view` |
| PATCH | `/admin/users/{id}/status` | `user.manage`，附加目标保护 |
| PUT | `/admin/users/{id}/roles` | OWNER 保留 `role.manage` |
| PUT | `/admin/users/{id}/upload-permission` | OWNER 保留 `user.grant_upload` |
| PUT | `/admin/users/{id}/permissions/{code}` | OWNER 保留 `permission.manage` |
| GET | `/admin/roles` | `user.view` |
| PUT | `/admin/roles/{code}/permissions` | OWNER 保留 `permission.manage` |
| GET | `/admin/permissions` | `user.view` |
| GET | `/admin/audit` | `audit.view` |

OpenAPI 文档在非生产环境可通过 `/api/docs` 查看。生产环境关闭交互文档，但保留 `/api/openapi.json` 供前端类型生成；
后续阶段若无需公开契约，可再限制该路径。

## 校园资料组织 API

以下路径也以 `/api/v1` 开头。列表返回 `{items, total}`，支持 `offset >= 0` 和 `1 <= limit <= 100`
（默认 24），按 `sort_order`、名称、ID 稳定排序。

| 方法 | 路径 | 作用 / 权限 |
| --- | --- | --- |
| GET | `/catalog/settings` | 公开：单校模式及默认学校 ID |
| GET | `/schools` | 公开：可见学校 |
| GET | `/colleges` | 公开：学院；可按 `school_id` 筛选 |
| GET | `/colleges/{id}` | 公开：学院基础详情 |
| GET | `/majors` | 公开：专业；可按 `school_id` / `college_id` 筛选 |
| GET | `/courses` | 公开：课程；可按 `school_id` / `college_id` / `major_id` 筛选 |
| GET | `/courses/{id}` | 公开：课程基础详情、可见关联专业与学院名称 |
| GET | `/resource-types` | 公开：启用资料类型 |
| GET | `/admin/taxonomy/{kind}` | `taxonomy.manage`：包含停用记录的分页列表 |
| POST | `/admin/taxonomy/{kind}` | `taxonomy.manage`：创建分类 |
| PATCH | `/admin/taxonomy/{kind}/{id}` | `taxonomy.manage`：修改分类 |
| DELETE | `/admin/taxonomy/{kind}/{id}` | `taxonomy.manage`：删除未被引用分类；成功 204 |
| PUT | `/admin/taxonomy/settings` | `taxonomy.manage`：设置单校展示范围 |

`kind` 固定为 `schools`、`colleges`、`majors`、`courses`、`resource-types`。
普通字段：`code`、`name`、可选 `description`、`is_active`（默认 true）、`sort_order`（默认 0）。
编码规范化为大写；学校/资料类型编码全局唯一，学院/专业/课程编码在所属学校内唯一。

创建学院和课程额外提供 `school_id`；创建专业提供 `college_id`，后端从学院推导学校。
课程创建或更新可提供 `major_ids` 数组（最多 200，不能重复），空数组表示没有专业关联。
关联只允许同校专业，新增关联要求专业及其父级启用；已有停用关联可保留，但公开详情隐藏它们。
PATCH 不允许更改父级归属；省略 `major_ids` 表示保持现有关系，提供数组则整体替换。
PATCH 必须至少包含一个字段，不允许显式 null 或未知字段。

单校设置请求为 `{single_school: boolean, default_school_id: UUID | null}`。
启用单校模式必须选定已启用学校；其他学校的公开列表和直接详情均被排除，详情返回 404。
已选定的单校默认学校不能停用；需先调整展示设置。
学校停用隐藏其学院、专业和课程；学院停用隐藏其专业与课程的该学院关联。
课程归属于学校，停用学院不会隐藏其他专业共用的课程。

外键引用或编码重复返回 409；不存在/跨校/停用的新增关联、错误字段返回 422。
后台写入沿用 Origin、Session、CSRF 校验，变更与审计日志事务绑定。

## 资料 API（阶段 3）

路径前缀仍为 `/api/v1`，写请求必须带正确 Origin 和会话 CSRF Token。

| 方法 | 路径 | 说明 / 权限 |
| --- | --- | --- |
| GET | `/documents/upload-options` | 大小和扩展名限制；document.upload |
| POST | `/documents/uploads` | JSON 初始化 Metadata；document.upload；201 |
| PUT | `/documents/uploads/{id}/content` | 原始文件字节；本人且 document.upload；202 |
| GET | `/documents` | 公开分页，只返回已发布资料；课程/类型/年份简单筛选 |
| GET | `/documents/{id}` | 公开 Metadata，非公开或已撤下返回 404 |
| GET | `/users/me/documents` | 本人的全部未撤下资料及处理状态 |
| GET | `/admin/documents` | 全库管理或审核权限；支持状态筛选 |
| GET | `/documents/{id}/manage` | 上传者或全库管理；含失败状态与操作资格 |
| GET | `/documents/{id}/preview` | document.view + 对象访问范围；分页提取文本 |
| GET | `/documents/{id}/file` | document.download + 对象访问范围；附件下载 |
| GET | `/documents/{id}/file?download=false` | document.view + 对象范围；PDF/图片内联，其余使用下载或文本预览 |
| PATCH | `/documents/{id}` | edit_own + 本人，或 edit_all；已发布编辑后重新待审 |
| POST | `/documents/{id}/review` | document.approve；approve / reject（拒绝需原因） |
| POST | `/documents/{id}/retry` | FAILED 原件重试；202；资格见权限文档 |
| DELETE | `/documents/{id}` | delete_own + 本人，或 delete_all；软撤下，204 |

初始化字段：filename、course_id、resource_type_id、year、可选 description / mime_type。
默认从文件名推导 title。PUT 的 Content-Type 可为实际 MIME 或 application/octet-stream；客户端声明不代替 Worker
的真实格式验证。空文件 422，超过限制 413，重复 Hash / 重复提交 / 状态冲突 409，越权 403 或对象隐藏 404。
202 表示文件已保存并进入后台处理；轮询我的上传或 manage 接口查看进度。传输失败且没有原件时需要重新上传。

PATCH 支持 title、course_id、resource_type_id、year、description、tags。Tags 最多 20 个，每个最多 40 字符。
列表默认 24，最多 100，offset 分页；预览默认每组 10 章节、最多 50，单章节展示前 20000 字符；完整文本仍保存
数据库供后续阅读与搜索。公开响应不包含 Hash、对象 Key、原始错误或存储凭证。

## 普通搜索、Star 与定位 API（阶段 4）

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| GET | `/search` | PostgreSQL 普通搜索与五类筛选，仅公开资料 |
| GET | `/search/uploaders` | 公开资料上传者 ID / 显示名称；offset / limit 分页，has_more |
| GET | `/documents/popular` | mode=recent（默认，30 天）或 stars；offset / limit |
| GET | `/users/me/starred` | 当前用户可见的收藏，按资料上传时间排序；offset / limit |
| GET | `/documents/{id}/star` | 当前用户 Star 状态及实时总数 |
| PUT | `/documents/{id}/star` | 幂等 Star；返回 starred=true 与 star_count |
| DELETE | `/documents/{id}/star` | 幂等 Unstar；返回 starred=false，不暴露隐藏资料的总数 |
| GET | `/documents/{id}/location/{chunk_id}` | 验证权限后返回命中分块、章节、页码、起止偏移 |

搜索参数：q（最多 200 字符、8 个不同检索词）、course_id、resource_type_id、year、file_type、uploader_id、
sort=relevance/stars/newest、offset（默认 0）、limit（默认 24，最多 100）。参数为普通文字和选择值，
不解释布尔表达式。空查询浏览全部公开资料；只有符号的非空查询返回空结果；超过检索词上限返回 422。

返回 `{items, total}`。每项包含既有 Resource Metadata，新增 keywords、star_count、recent_star_count、
matched_snippet、chunk_id、section_id、page_number。正文未命中时三个定位字段为 null；片段来自匹配正文或
Metadata，为纯文本，客户端必须以文本渲染，不可当作 HTML 插入。

点击结果使用 `/documents/{id}?chunk_id={chunk_id}#matched-content`。定位接口再次检查归属，失效 ID 返回 404，
用户应重新搜索。PDF 有实际页号时提供原文件 `#page=N` 跳转；没有物理页码的格式只定位章节/文本。

资料详情、列表及管理响应统一增加 star_count 和 keywords。Metadata PATCH 支持 keywords（最多 20 个，每个
1–40 字符），与 Tags 一样去重，修改已发布资料仍必须重新审核。上传表单不增加 Keywords 必填项。
## 阶段 5：阅读与私人记录

前缀 `/api/v1`，均需 Session、document.view 和资料可见性；写入还需 Origin + CSRF。

| Method | Path | 参数与返回 |
| --- | --- | --- |
| GET | `/documents/{id}/reader` | document、page_count、file_hash |
| GET | `/documents/{id}/reader/pages/{page}` | section_id、page_number、text |
| GET | `/documents/{id}/reader/search` | q(1–100 字符)、offset、limit(默认30/最多50)；items 与 has_more，每页首处命中的 snippet/anchor |
| GET | `/documents/{id}/reader/location/{chunk_id}` | 原定位字段及 anchor，跨文档分块 404 |
| GET | `/documents/{id}/reader/entries` | page 可选、offset、limit(默认50/最多100)；仅当前用户 items、has_more |
| POST | `/documents/{id}/reader/entries` | kind、anchor、content(最多10000)、color；201 返回记录 |
| PATCH | `/reader/entries/{id}` | version 必填，content / color 至少一个；非本人 404，旧版本 409 |
| DELETE | `/reader/entries/{id}` | query version 必填；204，非本人 404，旧版本 409 |

kind 为 HIGHLIGHT / ANNOTATION / NOTE；color 为 yellow / green / blue / pink。
标注和笔记必须提供非空 content，高亮必须提供非空 quote。POST 不接受 user_id。
返回记录含 id、kind、anchor、content、color、version、created_at、updated_at。
修改不允许更换所属文档、作者或定位点；需要移动定位时新建记录。

anchor 示例（仅结构示意，ID 必须换成实际资料与分块）：

```json
{
  "document_id": "11111111-1111-1111-1111-111111111111",
  "page_number": 3,
  "chunk_id": null,
  "text_range": {"start": 0, "end": 4, "source": "section_text", "unit": "codepoint"},
  "location": {"version": 1, "coordinate_space": "normalized_page", "section_id": null, "rects": []},
  "quote": "线性代数",
  "file_hash": null
}
```

page_number 从 1 开始。服务端校验资料/页码/分块/章节归属，回填真实 file_hash 与 section_id。
text_range 可空；section_text 按原文核验范围与 quote，pdf_text 使用客户端 PDF.js UTF-16 范围。
矩形 x/y/width/height 以页宽高归一化为 0–1，最多 200 个；quote 最多 5000 字符。
AI Citation 应由服务端真实检索分块构造，不能信任客户端自填摘录作为引用凭证。

旧 `/documents/{id}/location/{chunk_id}` 返回字段保持兼容并增加 anchor；没有物理页码的格式 anchor 可为 null。
文件 GET 支持单段 `Range: bytes=start-end`、开放结束位置和 suffix；合法范围返回 206 与 Content-Range / Content-Length / Accept-Ranges，
非法或多段范围返回 416 和 `Content-Range: bytes */size`。不带 Range 保持原 200 读取。每次请求均重新验证权限。
私人数据及文件响应 no-store；Audit Log 不保存私人正文。
## 阶段 6：BYOK AI

前缀 `/api/v1/ai`，所有接口要求有效 Session。写操作校验 Origin、CSRF；配置创建/修改和模型调用另需 `ai.use`。
配置列表、详情及删除仅限当前用户；失去 ai.use 后仍能删除自己的凭证。不存在 OWNER 越权读取分支。

| Method | Path | 说明 |
| --- | --- | --- |
| GET | `/providers` | Provider 列表、默认 Endpoint、allowed、supports_embedding、encryption_ready；不含 Key |
| PUT | `/providers` | OWNER 的 system.manage；body `{allowed: [...provider codes]}` |
| GET | `/configurations` | 当前用户配置列表 |
| POST | `/configurations` | 新建，201；最多 10 个配置 |
| GET | `/configurations/{id}` | 本人配置，越权/不存在均 404 |
| PUT | `/configurations/{id}` | 全量更新 Metadata；省略 api_key 保留原值，提供新值则覆盖 |
| DELETE | `/configurations/{id}` | 204；硬删除配置及同一行中的加密凭证 |
| POST | `/configurations/{id}/test` | 使用个人 Key/模型发送短消息，成功 `{ok: true}`；可能产生少量费用 |
| POST | `/invoke` | 非流式 chat / explain / summarize / translate / embedding |
| POST | `/stream` | SSE chat / explain / summarize / translate；不支持 embedding |

配置输入：provider、endpoint、model、enabled、is_default、api_key。
provider 为 openai / anthropic / gemini / deepseek / openai_compatible。api_key 是只写字段，8–512 个非空白 ASCII 字符。
公开响应仅包含 id、provider、endpoint、model、enabled、is_default、has_credential、created_at；不返回 Key 后缀或密文。
默认配置必须启用，每个用户最多一个默认项。更换 Provider / Endpoint 必须重新输入 Key，禁止自动转发旧凭证。
四个命名厂商仅使用指定官方 API 根地址；自定义地址仅允许公共 HTTPS、443 和不带查询/认证信息的基础路径。

调用输入：

```json
{
  "operation": "chat",
  "messages": [{"role": "user", "content": "解释什么是矩阵"}],
  "max_tokens": 2048
}
```

config_id 可选，省略使用当前用户默认配置。chat messages 只支持 user/assistant 文本角色；最多 30 条，单条最多 20000 字符。
explain / summarize / translate 使用 text，最多 30000 字符；translate 可提供 language。总输入字符最多 40000。
embedding 使用 text + embedding_model，显式指定服务商支持的向量模型；返回 `{embedding: [number, ...]}`。
其他非流式操作返回 `{text: "..."}`。max_tokens 默认2048，范围16–8192；模型是否支持该预算由厂商决定。
禁止通过接口任意覆盖 headers 或模型 API 路径。

流式响应为 `data: {"type":"delta","text":"..."}`，正常结束 `data: {"type":"done"}`。
已开始流式输出后的异常返回 `data: {"type":"error","code":"..."}`，不发送 done；前端必须检查终止事件。
开始输出前的权限/配置错误仍是普通 HTTP 错误。未配置默认项返回409，ai.use/Provider禁用403，越权配置404。
上游错误只返回固定错误码，例如 PROVIDER_AUTH_FAILED / PROVIDER_RATE_LIMITED / PROVIDER_TIMEOUT / PROVIDER_STREAM_INCOMPLETE。
本地 AI 请求限制为每用户每60秒20次；每次调用默认90秒总期限，网络连接超时8秒、读取空闲超时30秒。
调用不自动重试，避免重复消耗个人额度。Audit Log 记录配置修改、策略和调用尝试，不保存 Key、问题或答案。

## AI 阅读助手（阶段 7）

以下路径均以 `/api/v1` 为前缀。所有接口要求有效 Session、document.view 和当前资料的访问资格，写操作继续检查 Origin / CSRF。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/documents/{id}/ai/conversations` | 本人对此资料的对话，offset/limit 分页（默认20，最多50） |
| POST | `/documents/{id}/ai/conversations` | 创建本人对话，201；要求 ai.use |
| GET | `/ai/conversations/{id}/turns` | 本人对话消息，最新一页内按时间正序，offset/limit；返回 has_more |
| POST | `/ai/conversations/{id}/turns` | 构建预算内上下文并创建 QUEUED 消息，201；要求 ai.use |
| POST | `/ai/reading/turns/{id}/stream` | 只允许 QUEUED 开始一次；重新检查权限/配置/Allowlist；调用个人 Gateway |
| POST | `/ai/reading/turns/{id}/stop` | 幂等停止自己的 QUEUED/RUNNING 消息，204；无需保留 ai.use |

创建消息请求示例：

```json
{
  "config_id": "用户自己保存的配置 UUID",
  "operation": "chat",
  "scope": "page",
  "page_number": 3,
  "question": "请解释这里的公式",
  "language": "简体中文",
  "token_budget": 8192,
  "max_tokens": 1024,
  "mode": "new"
}
```

operation 为 chat/explain/summarize/translate；scope 为 selection/page/section/document。library 目前拒绝。
selection 提交 ReaderLocation v1；与文档、页码、hash、chunk/section 和文本范围的核验沿用阅读器。
section 可传 section_start/section_end，不传则当前页；指定时必须包含当前页且端点真实存在。
问题最多1000字符，chat 必填；config_id 必填且属于当前用户。
mode=retry/regenerate 时传 source_turn_id，只接受当前对话最新消息，沿用原问题/上下文范围，可更换 config_id。
retry 接受 FAILED/STOPPED；regenerate 接受 COMPLETE。各次尝试独立保存，不会覆盖历史。

返回消息包含 id/source_turn_id/status/question/operation/scope/model/answer/context/error_code/created_at。
context 包含预算、估算方式、截断/有限覆盖标志、实际片段参考页和历史对数。
不返回 credential、完整组装 prompt 或请求快照。其他用户、ADMIN、OWNER 对他人的消息/对话访问均404。
无效位置422，失去资料资格通常404，缺少权限403，活动对话冲突/重复启动409。
SSE 继续使用 delta/done/error；停止正常终止流，但历史状态为 STOPPED，不能把 done 当作 COMPLETE。
客户端从历史读取最终状态；数据库保存错误返回 HISTORY_UNAVAILABLE，不能显示为生成成功。
服务重启后，QUEUED 默认2分钟、RUNNING 为模型超时加30秒的期限过后，读取/新建时恢复为 FAILED/INTERRUPTED。


## Semantic Search / AI Research（阶段 8）

- `GET /api/v1/search/semantic?q=...&mode=hybrid`：登录 + document.view，无需个人 Key。q 1–500字符，NFKC/空白规范化；mode=hybrid/semantic；支持 course_id、resource_type_id、year、file_type、uploader_id；offset=0–120，limit=1–50（默认24）。返回 items、has_more、indexed、mode、model_key、notice。items 为 Chunk 命中，含 document_id/document_title/page_number/chunk_id/section/section_id/snippet/location/href/score/semantic_similarity。没有真实页码则为 null。
- `GET /api/v1/research/conversations`：本人的独立整库对话，offset/limit，与阅读器列表分开。
- `POST /api/v1/research/conversations`：创建独立对话，要求 document.view + ai.use；返回 id、created_at。
- 原 `POST /api/v1/ai/conversations/{id}/turns` 新增 `scope: library`，operation 必须为 chat，需非空 question 与本人 config_id。默认总预算8192/输出1024，范围沿用阶段7；独立 Research 对话只接受 library。
- 原 stream/stop/retry/regenerate 继续使用。library 的 SSE 是服务端校验完毕后的 delta + done，不展示未校验逐字流。history.context.citations 返回真实来源，内部 evidence 和 invocation 不向前端返回。页面与 Chunk 定位复用 reader/location 接口。
- `GET /api/v1/admin/embeddings`：要求 document.approve；任务列表与分页，包含 document_id、status、attempts、error_code。
- `POST /api/v1/admin/embeddings/{document_id}/retry`：要求 document.approve 和 CSRF，返回204，写 embedding.retry 审计；RUNNING / 未解析资料409，不存在或已删除404。

检索和创建 library turn 共用每用户30次/分钟限流，429表示频率过高；Redis或本地模型不可用503。LLM 沿用 BYOK 限流和 Provider Allowlist；没有证据的消息可 COMPLETE 并返回明确不足提示，不产生 Provider 调用。

Citation 含 document_id、document_title、page_number（nullable）、chunk_id、snippet、section、section_id、location、href 及内部本次证据编号。href 由服务端组成本站资料路径。引文校验失败不会展示模型自拟答案；证据中途撤销返回 EVIDENCE_CHANGED，需重新检索。
