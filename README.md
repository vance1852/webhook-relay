# Webhook 中继服务

一个基于 Flask + SQLAlchemy + Celery + Redis 的 Webhook 中继服务，支持签名验证、多目标转发、指数退避重试和日志查询。

## 功能特性

- 端点管理 CRUD API（创建、查看、更新、删除、启用/禁用）
- HMAC-SHA256 签名验证
- 多目标 URL 异步转发
- 指数退避重试机制（最多 5 次）
- 完整的请求和转发日志
- 按端点 ID 和时间范围筛选日志

## 环境要求

- Python 3.8+
- Redis

## 安装步骤

1. 安装依赖：

```bash
pip install -r requirements.txt
```

2. 确保 Redis 服务已启动（默认端口 6379）

## 启动服务

### 1. 启动 Redis

Windows:
```bash
# 如果你安装了 Redis，可以直接启动
redis-server
```

或者使用 Docker:
```bash
docker run -d -p 6379:6379 redis
```

### 2. 启动 Celery Worker

在项目目录下执行：

```bash
celery -A app.celery worker --loglevel=info --pool=solo
```

注意：Windows 下需要加上 `--pool=solo` 参数。

### 3. 启动 Flask 应用

新开一个终端窗口：

```bash
python app.py
```

Flask 应用将在 http://localhost:5000 启动。

## API 文档

### 1. 端点管理 API

#### 创建端点

```
POST /api/endpoints
Content-Type: application/json

{
  "name": "我的 webhook 端点",
  "target_urls": ["https://target1.example.com/webhook", "https://target2.example.com/webhook"],
  "enabled": true
}
```

响应：
```json
{
  "id": 1,
  "name": "我的 webhook 端点",
  "endpoint_id": "uuid-string",
  "secret": "secret-key",
  "receive_url": "http://localhost:5000/webhook/uuid-string",
  "target_urls": [...],
  "enabled": true,
  "created_at": "2024-01-01T00:00:00"
}
```

#### 获取所有端点

```
GET /api/endpoints
```

#### 获取单个端点

```
GET /api/endpoints/:id
```

#### 更新端点

```
PUT /api/endpoints/:id
Content-Type: application/json

{
  "name": "新名称",
  "target_urls": ["https://new-target.example.com/webhook"],
  "enabled": false
}
```

#### 删除端点

```
DELETE /api/endpoints/:id
```

### 2. Webhook 接收

```
POST /webhook/:endpoint_id
Content-Type: application/json
X-Webhook-Signature: sha256-signature

{
  "event": "test",
  "data": "Hello World"
}
```

响应：`202 Accepted`

### 3. 日志查询 API

```
GET /api/logs?endpoint_id=:endpoint_id&start_time=:start_time&end_time=:end_time
```

参数：
- `endpoint_id`: 端点 ID（可选）
- `start_time`: 开始时间，ISO 格式（可选）
- `end_time`: 结束时间，ISO 格式（可选）

## 测试

运行测试脚本验证整个流程：

```bash
python test_webhook.py
```
