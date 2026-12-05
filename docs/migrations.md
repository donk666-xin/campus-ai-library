# Database Migration Guide

所有结构由 Alembic 管理，当前 head 为 `0009_v1_completion`。生产禁止用 `create_all` 替代迁移，禁止删除数据以使 downgrade 通过。

| Revision | 变化 |
| --- | --- |
| 0001 | 用户、角色、权限、会话、唯一 OWNER、审计和数据库保护 |
| 0002 | 学校/学院/专业/课程、多专业关联、资料类型、单校设置 |
| 0003 | 资料、处理任务、章节与分块 |
| 0004 | 全文生成列和 GIN/trigram 索引、Star |
| 0005 | 私人阅读记录与版本化 Location |
| 0006 | BYOK 加密配置、Provider 策略 |
| 0007 | AI 对话与生成消息 |
| 0008 | pgvector、Embedding 任务、整库研究 |
| 0009 | 打赏偏好、订单、支付事件、沙箱账本、站点设置；tip.manage；任务状态索引 |

## 新安装

Compose 的 migrate 使用独立管理账号，在 API/Worker 启动前执行 `alembic upgrade head`。PostgreSQL 初始化脚本创建 `campus_app` 运行角色，迁移按表授予必要权限。不要用迁移账号长期运行 API。

## 已有部署升级

1. 完成数据库、对象、配置、密钥的一致性备份，并记录当前代码/镜像/Alembic 版本。
2. 停止 Web、API、Worker，保留数据库、Redis 和 MinIO。补充新环境变量；`setup_env.py` 不会合并或覆盖旧配置。
3. 构建新镜像，显式运行迁移。不要指望一个曾成功退出的旧 migrate 容器会自动重复执行。

```bash
docker compose stop web api worker
docker compose build
docker compose run --rm migrate
docker compose run --rm migrate alembic current
docker compose up -d api worker web
```

4. 核查健康状态、唯一 OWNER、现有资料/笔记/AI 历史、权限、搜索和下载。打开系统设置与任务后台；`tip.manage` 只由 OWNER 默认获得。

0009 的五张新表是空表，不搬迁既有资料；`site_settings` 在首次保存时建立，未保存时沿用环境默认值。新增索引可能在已有表上持锁，安排维护窗口。pgvector 模型资产不是数据库迁移的一部分，另按部署指南准备。

数据库超级用户可以更改受保护对象，属于运维信任边界；不得为升级临时关闭 OWNER / 审计保护后忘记恢复。

## 回退与验证

在专用空 `_test` 库执行 `python scripts/check_migrations.py`，依次升级、检查结构漂移、降至 base、重新升级并检查。这个脚本会删除测试结构，不能在生产运行。

包含用户/私人记录/订单的数据迁移提供拒绝破坏性降级的保护。0009 遇到订单、打赏偏好或站点设置时拒绝降级。空表回退保留休眠 `tip.manage` 权限代码，以遵守不可修改/删除的权限目录保护；重新升级用幂等插入恢复新表。完整空库降至 base 才删除目录本身。

生产发生故障优先前向修复，或在隔离环境演练后恢复完整备份。应用回退必须兼容当前数据库版本；不要只恢复数据库而丢失与其对应的文件对象和加密密钥。
