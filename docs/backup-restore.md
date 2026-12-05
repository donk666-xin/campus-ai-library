# 备份与恢复

资料发布状态、权限、审计、任务、章节与分块保存在 PostgreSQL；原始文件保存在私有对象存储。
仅备份数据库或仅备份对象不能完整恢复资料库。备份和凭证单独加密保管，不能提交 Git。

## 一致性备份

先停止所有资料写入及 Worker，保留数据库与 MinIO 服务。单机维护窗口可以执行：

```bash
docker compose stop web api worker
docker compose exec -T postgres sh -c 'umask 077; pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f /tmp/campus.dump'
docker compose cp postgres:/tmp/campus.dump ./campus.dump
docker compose exec -T postgres rm /tmp/campus.dump
```

上述方式避免旧版 PowerShell 的二进制 stdout 重定向损坏 dump。将宿主机备份目录设为仅管理员可读，并及时加密转移；不要在共享目录留存明文 dump。

以受控的存储管理账号使用 MinIO mc 或 S3 工具，将 S3_BUCKET 完整镜像到独立加密备份位置，保留所有
library/、uploads/ 对象和路径。工具会处理凭证，使用本机受控配置或交互输入，避免命令历史/日志泄漏。
不要在服务写入期间直接复制 MinIO 数据卷文件。使用对象 API 镜像，或停止 MinIO 后进行完整卷快照。
同时保存部署配置、加密的 `.env`、镜像版本、迁移版本和备份时间，之后重新启动 web、api、worker。

阶段 3 队列事实来源是 PostgreSQL；Redis 唤醒队列不需要用于资料恢复。Redis 认证限流数据可按运维策略备份。
公开库备份还包含账号与私有/拒绝资料，不能作为可公开下载的资料包。

## 恢复

1. 在隔离环境创建相同版本 PostgreSQL 和私有对象桶，初始化数据库运行账号 campus_app。
2. 保持 API / Worker 停止，对空数据库使用 pg_restore 恢复 dump；保留约束、触发器、授权和 OWNER 单行身份。
   恢复使用数据库管理账号，不使用 campus_app；目标角色名必须与备份一致。
3. 恢复全部对象到原桶内相同 Key 路径，重新初始化私有策略和独立存储账号。
4. 恢复站点配置与密钥；先验证数据完整性，再根据目标代码版本执行前向迁移。
5. 启动 Worker 与 API。QUEUED 任务继续处理，过期 RUNNING / UPLOADING 记录恢复为失败并可按状态重试。
6. 校验唯一 OWNER、用户权限、审计可读且不可改、资料数量、典型对象 Hash、已发布下载和非公开访问限制。
7. 验证成功后切回正式入口；不要在数据库缺少对应对象时开放服务。

定期在隔离环境做完整恢复演练。单纯生成 dump 或对象镜像不能替代恢复验证；当前阶段尚未执行生产备份演练。
## BYOK 凭证备份（阶段 6）

数据库备份包含 ai_configurations 的密文，不包含解密它所需的 AI_ENCRYPTION_KEY。将加密主密钥作为独立部署秘密备份，并限制读取权限。
恢复到新环境后先验证主密钥一致，再由受控测试用户执行连接测试；不要把解密后的 Key 导出到报告或日志。
删除个人 AI 配置清除在线记录，但不会追溯修改既有备份；备份按保留期销毁。非空凭证表禁止直接降级丢数据。

## AI 阅读对话（阶段 7）

全库备份自动包含 ai_conversations / ai_reading_turns：用户问题、脱敏后的上下文快照、回答、状态和归属。
这些数据是私人数据，不能随公开资料导出。对话正文没有端到端加密，备份介质与数据库访问必须受控。
删除 AI 配置只删除加密凭证，并将历史 config_id 置空；历史对话保留。重新选择自己的其他配置可重试停止/失败消息。
恢复后验证双账号和 OWNER 的历史隔离、资料下架后的访问限制，以及模型配置删除后的历史可读性。
运行中消息没有可恢复的服务商连接；超过 deadline 后读取会变为 FAILED/INTERRUPTED，保留最后一次成功保存的部分回答。


## 阶段 8 索引与研究历史

备份新增 chunk_embeddings / embedding_jobs 与 library Conversation/ReadingTurn。研究快照含检索到的正文片段，属于私人历史，不能随公开资料备份分享。已有密钥独立备份规则继续适用。

恢复主机先安装相同兼容版本 pgvector，再恢复数据库。保留模型目录、固定 revision 和 manifest；API/Worker 使用同一资产。索引可从原始解析 Chunk 重建，但不要删掉研究对话；向量表不是唯一资料来源。模型空间变更由 Worker 重新索引，检索时排除旧空间与未完成任务。

过期 RUNNING Embedding 任务变为 FAILED，审核员重试。包含整库研究历史的数据库禁止直接降级到阶段7，先备份并单独设计数据迁移，不能自动删历史以完成降级。

## V1 订单、品牌设置和恢复命令

全库备份包含 `tip_preferences`、`tip_orders`、`payment_events`、`sandbox_payments`、`site_settings` 及 Logo。事件幂等记录不可单独清空；订单状态、模拟 Provider 账本和事件必须作为一个一致性备份恢复。`PAYMENT_WEBHOOK_SECRET` 与其他部署秘密独立加密保管。所有现有订单都只是 Sandbox，不代表真实资产。

在隔离的空数据库、相同角色与扩展已准备后，用容器内文件恢复，避免跨 shell 二进制管道：

```bash
docker compose cp ./campus.dump postgres:/tmp/campus.dump
docker compose exec -T postgres sh -c 'pg_restore --exit-on-error --single-transaction -U "$POSTGRES_USER" -d "$POSTGRES_DB" /tmp/campus.dump'
docker compose exec -T postgres rm /tmp/campus.dump
```

目标必须为空，不能先执行应用迁移再导入同一套表，也不要对正在提供服务的库使用 `--clean`。扩展、角色和权限恢复错误必须解决，不能忽略退出状态后继续上线。

恢复验收追加：品牌名称/Logo/注册开关、关闭打赏偏好、订单双方隔离、重复同签名事件不重复记账、历史 Star Count 不因订单变化。恢复生产配置仍保持 `PAYMENT_PROVIDER=disabled`。本次未执行真实对象存储和整套生产备份恢复演练，需在上线前完成。
