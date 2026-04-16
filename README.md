# Webhook 中继服务

一个纯后端 REST API 服务，用于接收、验证和异步转发 Webhook 请求，支持多目标转发、指数退避重试和全链路日志查询。

## 技术栈

- **Web 框架**: Flask
- **ORM**: SQLAlchemy
- **异步任务**: Celery
- **消息代理**: Redis
- **数据库**: SQLite（方便测试）

## 核心功能

1. **端点管理 CRUD API**: 创建、查看、更新、删除、启用/禁用 Webhook 端点
2. **HMAC-SHA256 签名验证**: 验证外部系统请求的合法性
3. **异步转发**: 接收请求后立即返回 202，通过 Celery 异步转发到多个目标 URL
4. **指数退避重试**: 转发失败时自动重试，最多 5 次，重试间隔依次为 2s/4s/8s/16s/32s
5. **全链路日志**: 记录所有收到的请求和转发结果，支持按端点 ID 和时间范围筛选查询

## 启动步骤

### 1. 环境准备

- Python 3.8+
- Redis 服务（默认端口 6379）
  - Windows 可以下载 [Redis for Windows](https://github.com/tporadowski/redis/releases) 直接启动
  - Linux/Mac 可以通过包管理器安装：`sudo apt install redis-server` 或 `brew install redis`

### 2. 安装依赖

```bash
pip install -r requirements.txt
```

### 3. 启动服务

#### 步骤 1：启动 Redis 服务
```bash
# Windows（在Redis安装目录）
redis-server.exe

# Linux/Mac
redis-server
```

#### 步骤 2：启动 Celery Worker
```bash
# Windows 环境下需要添加 --pool=solo 参数
celery -A app.celery worker --loglevel=info --pool=solo

# Linux/Mac 环境
celery -A app.celery worker --loglevel=info
```

#### 步骤 3：启动 Flask 服务
```bash
python app.py
```

服务启动后访问：http://localhost:5000

## API 文档

### 1. 端点管理 API

#### 创建 Webhook 端点
```http
POST /api/endpoints
Content-Type: application/json

{
  "name": "测试端点",
  "target_urls": ["https://example.com/webhook1", "https://example.com/webhook2"],
  "enabled": true
}
```

响应：
```json
{
  "id": "endpoint-uuid",
  "name": "测试端点",
  "receive_url": "http://localhost:5000/webhook/endpoint-uuid",
  "secret": "secret-key",
  "target_urls": ["https://example.com/webhook1", "https://example.com/webhook2"],
  "enabled": true,
  "created_at": "2024-01-01T00:00:00"
}
```

#### 获取所有端点
```http
GET /api/endpoints
```

#### 获取单个端点详情
```http
GET /api/endpoints/{endpoint_id}
```

#### 更新端点
```http
PUT /api/endpoints/{endpoint_id}
Content-Type: application/json

{
  "name": "新名称",
  "target_urls": ["https://new-url.com/webhook"],
  "enabled": false
}
```

#### 删除端点
```http
DELETE /api/endpoints/{endpoint_id}
```

### 2. Webhook 接收端点

外部系统发送请求到 `receive_url`，需要在请求头中携带 `X-Webhook-Signature` 签名：
```http
POST /webhook/{endpoint_id}
Content-Type: application/json
X-Webhook-Signature: hmac-sha256-signature

{
  "event": "test",
  "data": "hello world"
}
```

签名生成方式：
```python
import hmac
import hashlib

secret = "your-endpoint-secret"
request_body = '{"event": "test", "data": "hello world"}'
signature = hmac.new(secret.encode('utf-8'), request_body.encode('utf-8'), hashlib.sha256).hexdigest()
```

验证通过后立即返回 `202 Accepted`。

### 3. 日志查询 API

```http
GET /api/logs?endpoint_id={endpoint_id}&start_time=2024-01-01T00:00:00&end_time=2024-01-02T00:00:00&page=1&per_page=20
```

响应：
```json
{
  "logs": [
    {
      "request_id": "request-uuid",
      "endpoint_id": "endpoint-uuid",
      "received_at": "2024-01-01T00:00:00",
      "request_body": "{\"event\": \"test\"}",
      "forward_results": [
        {
          "target_url": "https://example.com/webhook1",
          "status": "success",
          "retry_count": 0,
          "response_status": 200,
          "last_error": null,
          "completed_at": "2024-01-01T00:00:01"
        }
      ]
    }
  ],
  "total": 1,
  "page": 1,
  "per_page": 20,
  "total_pages": 1
}
```

## 测试

运行测试脚本验证完整流程：
```bash
python test_webhook.py
```
