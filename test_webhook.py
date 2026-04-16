import requests
import hmac
import hashlib
import json
import time
from flask import Flask, request
import threading

BASE_URL = 'http://localhost:5000'

def create_test_target_server():
    target_app = Flask(__name__)
    received_webhooks = []
    
    @target_app.route('/target1', methods=['POST'])
    def target1():
        data = request.get_json()
        received_webhooks.append({'target': 'target1', 'data': data})
        print(f'[Target 1] Received: {data}')
        return {'status': 'ok'}, 200
    
    @target_app.route('/target2', methods=['POST'])
    def target2():
        data = request.get_json()
        received_webhooks.append({'target': 'target2', 'data': data})
        print(f'[Target 2] Received: {data}')
        return {'status': 'ok'}, 200
    
    def run_server():
        target_app.run(port=5001, debug=False, use_reloader=False)
    
    server_thread = threading.Thread(target=run_server)
    server_thread.daemon = True
    server_thread.start()
    time.sleep(1)
    return received_webhooks

def compute_signature(secret, body):
    return hmac.new(
        secret.encode(),
        body.encode(),
        hashlib.sha256
    ).hexdigest()

def test_webhook_relay():
    print('=' * 60)
    print('Webhook Relay Service 测试脚本')
    print('=' * 60)
    
    print('\n[步骤 1] 启动测试目标服务器...')
    received_webhooks = create_test_target_server()
    print('✓ 测试目标服务器已启动 (http://localhost:5001)')
    
    print('\n[步骤 2] 创建 webhook 端点...')
    create_response = requests.post(
        f'{BASE_URL}/api/endpoints',
        json={
            'name': '测试端点',
            'target_urls': [
                'http://localhost:5001/target1',
                'http://localhost:5001/target2'
            ],
            'enabled': True
        }
    )
    
    if create_response.status_code != 201:
        print(f'✗ 创建端点失败: {create_response.text}')
        return
    
    endpoint = create_response.json()
    print(f'✓ 端点创建成功')
    print(f'  - ID: {endpoint["id"]}')
    print(f'  - Secret: {endpoint["secret"]}')
    print(f'  - 接收 URL: {endpoint["receive_url"]}')
    print(f'  - 目标 URL: {endpoint["target_urls"]}')
    
    print('\n[步骤 3] 获取所有端点列表...')
    list_response = requests.get(f'{BASE_URL}/api/endpoints')
    endpoints = list_response.json()
    print(f'✓ 共找到 {len(endpoints)} 个端点')
    
    print('\n[步骤 4] 发送带正确签名的 webhook...')
    webhook_body = json.dumps({'event': 'test', 'data': 'Hello Webhook!', 'timestamp': int(time.time())})
    signature = compute_signature(endpoint['secret'], webhook_body)
    
    webhook_response = requests.post(
        f'{BASE_URL}/webhook/{endpoint["id"]}',
        data=webhook_body,
        headers={
            'X-Webhook-Signature': signature,
            'Content-Type': 'application/json'
        }
    )
    
    if webhook_response.status_code == 202:
        print(f'✓ Webhook 已接受，状态码: {webhook_response.status_code}')
        log_id = webhook_response.json()['log_id']
        print(f'  - 日志 ID: {log_id}')
    else:
        print(f'✗ Webhook 发送失败: {webhook_response.status_code} - {webhook_response.text}')
    
    print('\n[步骤 5] 测试错误签名...')
    bad_signature = compute_signature('wrong-secret', webhook_body)
    bad_response = requests.post(
        f'{BASE_URL}/webhook/{endpoint["id"]}',
        data=webhook_body,
        headers={
            'X-Webhook-Signature': bad_signature,
            'Content-Type': 'application/json'
        }
    )
    
    if bad_response.status_code == 401:
        print(f'✓ 错误签名正确被拒绝，状态码: {bad_response.status_code}')
    else:
        print(f'✗ 错误签名测试失败: {bad_response.status_code}')
    
    print('\n[步骤 6] 等待 Celery 任务执行...')
    time.sleep(3)
    
    print(f'\n[步骤 7] 检查目标服务器接收情况...')
    print(f'✓ 目标服务器共收到 {len(received_webhooks)} 个 webhook')
    for idx, wh in enumerate(received_webhooks, 1):
        print(f'  {idx}. {wh["target"]}: {wh["data"]}')
    
    print('\n[步骤 8] 查询日志...')
    logs_response = requests.get(f'{BASE_URL}/api/logs?endpoint_id={endpoint["id"]}')
    logs = logs_response.json()
    print(f'✓ 共找到 {len(logs)} 条日志记录')
    for log in logs:
        print(f'  - ID: {log["id"]}, 状态: {log["status"]}, 重试次数: {log["retry_count"]}')
        print(f'    接收时间: {log["received_at"]}')
        if log['target_results']:
            print(f'    目标结果: {log["target_results"]}')
    
    print('\n[步骤 9] 更新端点...')
    update_response = requests.put(
        f'{BASE_URL}/api/endpoints/{endpoint["id"]}',
        json={'name': '更新后的测试端点', 'enabled': False}
    )
    if update_response.status_code == 200:
        updated = update_response.json()
        print(f'✓ 端点已更新: {updated["name"]}, 启用状态: {updated["enabled"]}')
    
    print('\n[步骤 10] 测试禁用的端点...')
    disabled_response = requests.post(
        f'{BASE_URL}/webhook/{endpoint["id"]}',
        data=webhook_body,
        headers={
            'X-Webhook-Signature': signature,
            'Content-Type': 'application/json'
        }
    )
    if disabled_response.status_code == 404:
        print(f'✓ 禁用的端点正确返回 404')
    
    print('\n[步骤 11] 重新启用端点...')
    toggle_response = requests.post(f'{BASE_URL}/api/endpoints/{endpoint["id"]}/toggle')
    if toggle_response.status_code == 200:
        toggled = toggle_response.json()
        print(f'✓ 端点状态已切换，启用状态: {toggled["enabled"]}')
    
    print('\n[步骤 12] 删除端点...')
    delete_response = requests.delete(f'{BASE_URL}/api/endpoints/{endpoint["id"]}')
    if delete_response.status_code == 204:
        print(f'✓ 端点已删除')
    
    print('\n' + '=' * 60)
    print('测试完成！')
    print('=' * 60)
    print('\n注意事项:')
    print('1. 确保 Redis 服务正在运行')
    print('2. 确保 Celery worker 已启动: celery -A app.celery worker --loglevel=info --pool=solo')
    print('3. 确保 Flask 应用已启动: python app.py')

if __name__ == '__main__':
    try:
        test_webhook_relay()
    except requests.exceptions.ConnectionError:
        print('\n✗ 无法连接到服务器，请确保:')
        print('  1. Flask 应用正在运行 (python app.py)')
        print('  2. Redis 服务正在运行')
        print('  3. Celery worker 已启动')
    except Exception as e:
        print(f'\n✗ 测试出错: {e}')
        import traceback
        traceback.print_exc()