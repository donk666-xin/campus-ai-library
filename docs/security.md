# Security Guide / V1 安全检查

本指南记录已实现边界和部署责任，不是独立渗透测试证明。详细结果见 [V1 报告](v1-report.md)，私密报告渠道规则见 [SECURITY.md](../SECURITY.md)。

| 检查项 | 当前防线与验证范围 |
| --- | --- |
| Authentication | Argon2id、随机 Session、只存摘要、Cookie HttpOnly/SameSite、退出撤销、禁用用户拒绝访问 |
| Authorization / 提权 | 后端实时 RBAC + 显式覆盖；四项 OWNER 控制面不可委派；身份数据库触发器；普通账号不能创建第二 OWNER |
| IDOR | 资料状态与权限、私人阅读记录、AI 配置/历史、订单双方分别过滤；OWNER 无私人记录绕过 |
| CSRF | 精确 Origin + Session 绑定 CSRF；只对精确支付 POST 路径改用签名身份 |
| SQL Injection | ORM 绑定参数、固定枚举/排序、搜索 LIKE 转义；动态标识不接受用户输入 |
| XSS | 用户正文按文本渲染；文件 sandbox/nosniff；Logo 图片限量解码再编码，不接受 SVG/远程 URL；无任意 HTML 注入 |
| 上传 / MIME 伪装 | 扩展与文件签名、深度解析验证、限制大小/ZIP 展开/像素/页数/时间；Office 不执行宏；解析独立进程 |
| Path Traversal | 对象 Key 由服务端生成，文件名不直接成为存储路径；私有桶，不公开匿名对象链接 |
| Rate Limit | Redis 认证 IP/账号限流、AI/语义/打赏用户限流；Redis 不可用安全失败；上传数量和重试次数限制 |
| BYOK / Secret Leakage | AES-256-GCM、AAD 绑定配置与用户；Key 不回读；验证错误不回显输入；上游错误脱敏、反射密钥过滤 |
| SSRF | 公共 HTTPS/443、DNS 结果校验并固定连接 IP、TLS 校验、不跟重定向/环境代理 |
| Payment Webhook | HMAC、300秒时间窗、16KiB上限、金额/币种/交易号匹配、事件去重、行锁、终态约束、审计同事务 |
| API Validation | StrictModel 拒绝额外字段、UUID/长度/分页边界、金额 strict integer；前端状态不作为可信支付依据 |
| 审计 | 关键权限、资料、支付和系统设置变化只追加；失败回滚；不存密钥、原始文档或私人问题/回答 |

## 运维信任边界

OWNER 是应用控制者；数据库超级用户、主机管理员、备份管理员及加密主密钥持有者仍能访问底层数据。私人笔记/对话是应用访问隔离，不是端到端加密。不要把数据库备份当作公开资料导出。

迁移/OWNER 初始化使用管理账号，API/Worker 使用 `campus_app`。独立 S3 桶范围凭证与 MinIO root 凭证分离；数据库/Redis/MinIO 不开放公网。`.env` 权限限制到运行用户，密钥不放 `NEXT_PUBLIC_*`、命令参数、监控标签或错误追踪附件。

生产必须 HTTPS，`ENVIRONMENT=production`、正确 `PUBLIC_ORIGIN`、`COOKIE_SECURE=true`，真实域名证书与安全响应头由入口代理管理。普通全文搜索和 Webhook 没有独立应用 IP 限流，须在可信入口限制请求速率、连接数、body 大小和时间；不得直接把 API 暴露给公网绕过入口。

Next.js 同源转发时 API 看到的 IP 可能是代理地址；不要直接信任浏览器传入的 X-Forwarded-For。生产按 [部署说明](deployment.md) 使用覆盖转发头的可信代理，只让 Uvicorn 信任实际代理来源；否则认证 IP 限流可能把全站学生算成一个地址。校园 NAT 下还要基于真实流量调整 IP 阈值，账号限流继续保留。

## 明确未覆盖的事项

- 尚未完成真实浏览器交互与第三方 Provider 联调；自动测试不能证明所有客户端/服务商行为一致。
- 未增加杀毒引擎、内容版权自动判定、恶意文件沙箱集群；当前为有授权上传、格式验证、资源限制与审核。需要时由部署方增加扫描步骤。
- 数据库/运行依赖和镜像需持续安全更新；本次未完成在线漏洞库扫描。MinIO 默认镜像标签需在生产固定到实测 digest。
- 未实现邮件验证、密码找回、MFA、自助删除账号、自动密钥轮换；不要以这些未实现功能宣传身份保证。
- 前端没有完整 nonce CSP；已有 React 文本输出和安全响应头。部署自定义 CSP 时需验证 Next.js、PDF Worker/WASM、SSE，不能直接添加一条会破坏功能的规则。
- 提示注入仍可能影响模型回答；资料只作为数据，无工具执行权限。Citation 验证防止虚构出处，但不能自动验证每个结论的语义正确性。
- 无真实支付；未来接入需重新审核 Provider、商户、回调、退款、对账与远程 I/O 的事务边界。

上线前在隔离环境完成 Compose、真实 Redis/MinIO/OCR、双账号隐私、反向代理限流、备份恢复及浏览器验收。发现异常先关闭受影响入口、保留审计、修复和轮换受影响凭证，不在公开 Issue 中传播秘密。
