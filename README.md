# Webhook Relay Service

一个基于 Flask + SQLAlchemy + Celery + Redis 的 Webhook 中继服务。

## 功能特性

- 用户通过 API 注册 webhook 端点，系统生成唯一接收 URL 和 secret 密钥
- 验证 HMAC-SHA256 签名（请求头 X-Webhook-Signature）
- Celery 异步转发 webhook 到多个目标 URL
- 指数退避重试机制（最多 5 次）
- 完整的请求和转发日志记录
- 端点管理 CRUD API
- 日志查询 API，支持按端点 ID 和时间范围筛选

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
# 如果你使用的是 Redis for Windows，直接运行 redis-server.exe
# 或者使用 Docker：
docker run -d -p 6379:6379 redis
```

Linux/Mac:
```bash
redis-server
```

### 2. 启动 Celery Worker
Windows:
```bash
celery -A app.celery worker --loglevel=info --pool=solo
```

Linux/Mac:
```bash
celery -A app.celery worker --loglevel=info
```

### 3. 启动 Flask 应用
```bash
python app.py
```

服务将在 http://localhost:5000 启动

## API 文档

### 端点管理

#### 创建端点
```
POST /api/endpoints
Content-Type: application/json

{
  "name": "我的 webhook",
  "target_urls": ["https://example.com/webhook1", "https://example.com/webhook2"],
  "enabled": true
}
```

#### 获取所有端点
```
GET /api/endpoints
```

#### 获取单个端点
```
GET /api/endpoints/<endpoint_id>
```

#### 更新端点
```
PUT /api/endpoints/<endpoint_id>
Content-Type: application/json

{
  "name": "新名称",
  "target_urls": ["https://new-url.com/webhook"],
  "enabled": false
}
```

#### 删除端点
```
DELETE /api/endpoints/<endpoint_id>
```

#### 切换端点启用状态
```
POST /api/endpoints/<endpoint_id>/toggle
```

### 接收 Webhook

```
POST /webhook/<endpoint_id>
X-Webhook-Signature: <hmac_sha256_signature>
Content-Type: application/json

{ "event": "test" }
```

### 日志查询

#### 查询所有日志
```
GET /api/logs
```

#### 按端点 ID 查询
```
GET /api/logs?endpoint_id=<endpoint_id>
```

#### 按时间范围查询
```
GET /api/logs?start_time=2024-01-01T00:00:00&end_time=2024-12-31T23:59:59
```

#### 获取单条日志
```
GET /api/logs/<log_id>
```

## 签名计算

使用 HMAC-SHA256 算法，对请求体进行签名：

```python
import hmac
import hashlib

secret = "your_endpoint_secret"
body = '{"event": "test"}'
signature = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
```

## 运行测试

```bash
python test_webhook.py
```