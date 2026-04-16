import requests
import hmac
import hashlib
import json
import time
from threading import Thread
from flask import Flask, request

# 配置
BASE_URL = "http://localhost:5000"
TEST_SERVER_PORT = 5001
received_webhooks = []

# 启动测试接收服务器
def start_test_server():
    app = Flask(__name__)
    
    @app.route('/test-webhook', methods=['POST'])
    def test_webhook():
        data = request.get_json()
        received_webhooks.append(data)
        print(f"✓ 测试服务器收到转发请求: {json.dumps(data, indent=2)}")
        return '', 200
    
    app.run(port=TEST_SERVER_PORT, debug=False, use_reloader=False)

def main():
    print("=== Webhook 中继服务测试 ===")
    
    # 1. 启动测试服务器
    print("\n1. 启动测试接收服务器...")
    server_thread = Thread(target=start_test_server, daemon=True)
    server_thread.start()
    time.sleep(1)  # 等待服务器启动
    
    # 2. 创建 Webhook 端点
    print("\n2. 创建 Webhook 端点...")
    create_data = {
        "name": "测试端点",
        "target_urls": [f"http://localhost:{TEST_SERVER_PORT}/test-webhook"]
    }
    response = requests.post(f"{BASE_URL}/api/endpoints", json=create_data)
    if response.status_code != 201:
        print(f"❌ 创建端点失败: {response.text}")
        return
    
    endpoint = response.json()
    endpoint_id = endpoint['id']
    receive_url = endpoint['receive_url']
    secret = endpoint['secret']
    print(f"✅ 创建成功:")
    print(f"   端点ID: {endpoint_id}")
    print(f"   接收URL: {receive_url}")
    print(f"   密钥: {secret}")
    
    # 3. 发送测试 Webhook
    print("\n3. 发送测试 Webhook 请求...")
    test_payload = {
        "event": "order.created",
        "data": {
            "order_id": "123456",
            "amount": 99.99,
            "customer": "张三"
        },
        "timestamp": int(time.time())
    }
    payload_str = json.dumps(test_payload, separators=(',', ':'))
    
    # 生成签名
    signature = hmac.new(
        secret.encode('utf-8'),
        payload_str.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()
    
    headers = {
        'Content-Type': 'application/json',
        'X-Webhook-Signature': signature
    }
    
    response = requests.post(receive_url, data=payload_str, headers=headers)
    if response.status_code != 202:
        print(f"❌ 发送失败: {response.status_code} {response.text}")
        return
    print("✅ Webhook 发送成功，服务返回 202 Accepted")
    
    # 4. 等待异步转发完成
    print("\n4. 等待异步转发处理...")
    time.sleep(3)
    
    # 5. 验证接收结果
    print("\n5. 验证转发结果:")
    if received_webhooks:
        print("✅ 测试服务器已收到转发的 Webhook:")
        print(json.dumps(received_webhooks[0], indent=2, ensure_ascii=False))
    else:
        print("❌ 测试服务器未收到转发请求")
    
    # 6. 查询日志
    print("\n6. 查询请求日志:")
    logs_response = requests.get(f"{BASE_URL}/api/logs", params={"endpoint_id": endpoint_id})
    logs = logs_response.json()
    if logs['logs']:
        log = logs['logs'][0]
        print(f"✅ 日志查询成功:")
        print(f"   请求ID: {log['request_id']}")
        print(f"   接收时间: {log['received_at']}")
        for res in log['forward_results']:
            print(f"   转发结果: {res['status']}, 目标URL: {res['target_url']}, 响应码: {res['response_status']}, 重试次数: {res['retry_count']}")
    else:
        print("❌ 未找到请求日志")
    
    # 7. 清理：删除测试端点
    print("\n7. 清理测试资源...")
    requests.delete(f"{BASE_URL}/api/endpoints/{endpoint_id}")
    print("✅ 测试完成!")

if __name__ == "__main__":
    main()
