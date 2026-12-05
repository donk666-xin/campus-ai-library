# 权限矩阵

| 权限 | USER 默认 | ADMIN 默认 | OWNER |
| --- | --- | --- | --- |
| document.view | ✓ | ✓ | ✓ |
| document.download | ✓ | ✓ | ✓ |
| document.upload | — | — | ✓ |
| document.edit_own | ✓ | ✓ | ✓ |
| document.delete_own | ✓ | ✓ | ✓ |
| document.edit_all | — | — | ✓ |
| document.delete_all | — | — | ✓ |
| document.approve | — | — | ✓ |
| user.view | — | ✓ | ✓ |
| user.manage | — | ✓ | ✓ |
| user.grant_upload | — | — | ✓ 保留 |
| role.manage | — | — | ✓ 保留 |
| permission.manage | — | — | ✓ 保留 |
| ai.use | ✓ | ✓ | ✓ |
| system.manage | — | — | ✓ 保留 |
| audit.view | — | ✓ | ✓ |
| taxonomy.manage | — | — | ✓ 可委派 |
| tip.manage | — | — | ✓ 可委派 |

上传撤销写入显式 allowed=false，即使角色默认授予上传也仍然拒绝。
用户覆盖 allowed=null 表示清除覆盖、恢复角色继承，只有 OWNER 可操作。
role.manage、permission.manage、user.grant_upload、system.manage 不可向 ADMIN/USER 委派。
OWNER 不出现在角色选择器，用户管理 API 全部拒绝操作 OWNER 的身份、状态和核心权限。
注册 schema 禁止额外字段，不能传 role、status、permission 或 owner 信息。

`taxonomy.manage` 控制全部校园分类后台读写及单校展示设置，包括学校、学院、专业、课程和资料类型。
OWNER 可向 USER / ADMIN 用户单独授予，也可授予 USER / ADMIN 角色；显式拒绝仍优先。
它不包含用户管理、权限委派或其他系统设置权限。分类变更与审计在同一事务内提交。
普通浏览接口公开，只返回当前展示范围内的启用分类；分类管理页使用后端权限校验。

## 资料接口

- 公开资料列表和 Metadata：只展示 PUBLISHED 且分类展示范围有效的资料。
- 上传初始化及二进制传输：`document.upload`；传输完成重新验证权限和账号状态。
- 预览与下载：分别要求 `document.view` 和 `document.download`，同时验证发布状态或私有对象访问资格。
- 非公开资料：仅上传者或具有 `document.approve` / `document.edit_all` / `document.delete_all` 的用户可访问。
- Metadata 编辑：本人 + `document.edit_own`，或 `document.edit_all`；正在上传/处理中不可编辑。
- 审核：仅 `document.approve`，且必须处理 READY、状态待审核；此权限不自动包含 Metadata 编辑。
- Retry：本人 + `document.upload`，或全库管理权限；仅有原件且未达尝试上限的 FAILED 资料允许重试。
- 撤下：本人 + `document.delete_own`，或 `document.delete_all`，同时取消未完成任务。

ADMIN 默认没有上传、审核或全库编辑权限。OWNER 可单独委派这些权限，资料操作不能绕过已有 OWNER 身份保护。
上传、失败、处理完成、重试、编辑、审核、撤下和文件读取记录审计；不记录文件内容、凭证或原始解析异常。

## 搜索与 Star

- 搜索、热门、上传者筛选公开，但只返回当前公开可见资料及其匹配片段。
- Star、Star 状态、自己的收藏列表要求有效登录与 document.view。资料须已发布且在展示范围内。
- Unstar 仅能操作当前会话用户自己的关联；即使资料后来被撤下或本人失去 document.view，仍可清除自己的收藏。
- Star / Unstar 沿用 Origin、CSRF 校验；不接收可伪造的 user_id 参数。
- 正文定位要求 document.view，并同时校验资料范围及 chunk_id 所属资料；私有资料沿用上传者/全库管理边界。
- 默认角色权限不变，没有新增管理员或 OWNER 控制面授权。Star 不是付费能力。
## 阶段 5：私人阅读记录

- 阅读信息、文档内搜索、页文本、位置和私人记录要求有效 Session、document.view，以及当前资料访问资格。
- 记录作者仅从会话确定；列表始终过滤当前 user_id；写操作同时过滤记录 ID 与 user_id。
- OWNER / ADMIN / 资料上传者 / 审核员均不能读取或修改其他学生的私人记录，无角色绕过分支。
- 查看非公开资料的管理资格只适用于资料本身，不扩展到私人笔记。
- 新建/编辑/删除遵守 Origin、CSRF 和事务审计；编辑/删除带 version 防止覆盖其他标签页的更新。
- 资料不再可见或失去 document.view 后，对应私人记录保留但阅读接口不再提供访问。
- 不新增 Role 或 Permission。数据库运维访问不在 API 隔离边界内；此版本没有端到端加密。
## 阶段 6：BYOK AI

- `ai.use`：创建/编辑本人配置、测试连接、调用 chat / stream / explain / summarize / translate / embedding。
- 配置列表/详情/删除始终按会话 user_id 过滤；即使 ai.use 被撤销，仍允许本人清理凭证。
- OWNER 的 `system.manage` 控制 Allowed AI Providers，ADMIN 无此权限，不能通过角色或用户覆盖取得。
- OWNER 可以管理平台政策，但没有查看学生 API Key 或越权操作学生配置的 API/后台界面。
- 每次调用重新验证 Provider 允许状态及配置 Enabled；禁用不删除记录。已发出请求不做远程撤回。
- 非 AI 的搜索、阅读、下载、Star 和私人笔记不依赖个人 AI 配置或站点加密密钥。
- 加密保护数据库静态内容；持有运行环境和加密主密钥的系统维护者仍具备技术解密能力，不宣称端到端加密。

## 阶段 7：AI Reading Assistant

- 新建对话/消息和开始生成要求 ai.use + document.view + 当前资料访问资格。
- 历史列表、消息和停止操作始终通过会话用户过滤；OWNER / ADMIN 不可访问学生私有对话。
- ai.use 被撤销后，可阅读仍有资料权限的本人历史、停止本人生成；不能发起新生成。
- 资料下架或失去资料访问资格后，其对话保留但不再可读；配置 Enabled 和 Provider Allowlist 在开始生成时重新验证。
- 消息使用用户选择的私有配置，不接受用户指定的 user_id、他人配置或任意系统提示。整库范围已在阶段8通过单独证据检索开放。
- 审计只记录消息 ID、资料 ID、operation/scope 和调用尝试，不记录问题、片段或回答。
- 对话正文为私有应用数据，不是端到端加密；数据库运维权限仍必须严格控制。


## 阶段 8 权限

| 操作 | 后端要求 |
| --- | --- |
| 语义/混合搜索 | 登录 + document.view；无需 ai.use / API Key |
| 新建整库研究对话/消息、启动生成 | document.view + ai.use + 对话归本人 + 本人启用 AI 配置与允许的 Provider |
| 研究历史、停止 | 对话归本人，满足当前文档/整库的阅读权限；逐条检查证据仍公开 |
| 查看 Embedding 任务、重试 | document.approve；重试写审计并要求已解析且未删除资料 |

OWNER 不会绕过研究历史的用户隔离，也不会让私有、审核中、拒绝或已删除资料成为整库证据。
读取资料仍采用原有权限规则；Citation 不提供越权直链。服务器保留证据快照用于校验，不将内部上下文完整返回客户端。

## V1 打赏与站点管理

| 操作 | 后端要求 |
| --- | --- |
| 查看资料打赏开关 | 资料当前公开可见；不泄露非公开资料 |
| 修改打赏偏好 | 有效登录，只能修改自己；CSRF / Origin |
| 创建订单 | 登录 + document.view；当前公开资料；收款人启用且未禁用；禁止给自己打赏 |
| 个人订单/查询 | 只能访问当前用户作为付款人或收款人的订单 |
| 沙箱模拟 | 仅付款人；仅非生产且启用 Sandbox；限流与审计 |
| 管理订单/Provider 查询 | tip.manage；无任意金额/状态修改接口 |
| 支付回调 | 无浏览器 Session；严格签名、时间窗、订单字段匹配、事件去重 |
| 站点名称/Logo/主题色/注册开关 | system.manage，OWNER 专有 |
| 处理任务/索引任务后台 | document.approve；重试还走原有状态、次数与对象权限检查 |

`tip.manage` 只授予明确需要查看付款人与收款人 ID 的管理员。支付、资料和 Star 之间没有付费授权分支；即使撤销该管理权限也不影响学生的非 AI 资料能力。
