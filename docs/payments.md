# 自愿打赏与支付沙箱

Star 是收藏和社区认可；Tip 是对贡献者的自愿感谢。支付状态不参与阅读、下载、搜索、Star、AI 权限或排名判断。未开启支付不影响任何资料功能。

V1 仅实现 `TipService`、`PaymentProvider` 协议、订单状态机及 Mock/Sandbox。没有接入真实商户、收款人账户、结算、提现或真实退款。贡献者可以在 `/me/tips` 开关打赏；发布资料上的入口只在贡献者开启后展示，不预选金额、不自动弹出支付。

## 配置与操作

默认 `PAYMENT_PROVIDER=disabled`。开发/测试环境可以设置 `PAYMENT_PROVIDER=sandbox`，并提供至少32字符的独立随机 `PAYMENT_WEBHOOK_SECRET`；环境生成脚本会生成该密钥。`ENVIRONMENT=production` 明确拒绝启用 Sandbox。

学生选择金额和币种后建立模拟订单，订单卡片标注模拟/不涉及真实资金，可模拟支付成功、失败、取消或退款。模拟接口只允许付款人操作，服务端先更新独立模拟 Provider 账本，再通过签名验证路径更新业务订单。前端的“成功”提示或任意 status 参数不能直接改变真实订单状态。

金额使用整数最小单位，当前沙箱支持 CNY/USD/EUR、1–100000 最小单位（0.01–1000.00），没有汇率换算。真实 Provider 的币种、限额和收款规则要在用户选择具体平台后另行实现。

```mermaid
stateDiagram-v2
    [*] --> CREATED
    CREATED --> PENDING
    CREATED --> FAILED
    CREATED --> CANCELLED
    PENDING --> PAID
    PENDING --> FAILED
    PENDING --> CANCELLED
    PAID --> REFUNDED
```

REFUNDED 为终态；晚到的 CREATED/PENDING 不回退状态，退款后的旧 PAID 不恢复为支付成功。冲突终态返回409，需可信 Provider 查询核对。重复同状态事件不重复完成付款。

## Webhook 契约

`POST /api/v1/payments/webhooks/sandbox`，请求体最大16KiB；只有该精确 POST 路径免除浏览器 Origin 检查。验证方式：

- `X-Payment-Timestamp`：Unix 秒，和服务端时间差不超过300秒。
- `X-Payment-Signature`：`HMAC-SHA256(secret, timestamp + '.' + raw_body)` 的十六进制串，常量时间比较；以原始字节签名。
- JSON 字段：`event_id`、`order_id`、`transaction_id`、`amount_minor`、`currency`、`status`；严格校验额外字段和数值类型。
- 订单、Provider、交易号、金额和币种必须完全匹配后端订单，不能信任客户端回调参数。
- `(provider,event_id)` 唯一并保存规范化载荷 Hash；重复相同事件幂等，同 ID 不同载荷409；订单行锁协调并发。
- 创建订单使用 `(payer_id,idempotency_key)` 唯一约束；相同键不同订单信息409。成功状态与事件、审计同事务保存。

时间窗阻止过期重放，事件去重阻止窗内重复记账。保持服务端时钟同步。Provider 密钥不发送前端、不记日志；请求错误不回显完整请求体。生产入口还需大小、连接和请求频率限制。

## 权限与扩展边界

个人订单列表仅返回当前付款人/收款人的记录。后台需要 `tip.manage`；可查看订单和向 Provider 刷新状态，不能任意修改状态、金额或受益人。OWNER 可以委派此权限，ADMIN 默认没有。

未来真实适配器要按所选 Provider 实现签名、商户/收款人校验、远程创建幂等、可信查询和退款，并设计网络调用不持有全局权限锁的短事务、超时补偿和对账。Sandbox 的同步本地账本不等于生产支付基础设施；本阶段不作真实支付接入或 V2 开发。
