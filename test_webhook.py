import hmac
import hashlib
import json
import time
from threading import Thread
from flask import Flask, request
import requests

BASE_URL = 'http://localhost:5000'

received_webhooks = []

mock_target_app = Flask(__name__)

@mock_target_app.route('/webhook1', methods=['POST'])
def webhook1():
    data = request.get_json()
    received_webhooks.append({
        'target': 'target1',
        'data': data,
        'headers': dict(request.headers)
    })
    print(f'[Target 1] 收到 webhook: {data}')
    return {'status': 'ok'}, 200

@mock_target_app.route('/webhook2', methods=['POST'])
def webhook2():
    data = request.get_json()
    received_webhooks.append({
        'target': 'target2',
        'data': data,
        'headers': dict(request.headers)
    })
    print(f'[Target 2] 收到 webhook: {data}')
    return {'status': 'ok'}, 200

def start_mock_target():
    mock_target_app.run(port=5001, debug=False, use_reloader=False)

def create_signature(secret, payload):
    return hmac.new(
        secret.encode(),
        payload.encode(),
        hashlib.sha256
    ).hexdigest()

def test_full_flow():
    print('=' * 60)
    print('开始测试 Webhook 中继服务完整流程')
    print('=' * 60)
    
    print('\n[步骤 1] 启动模拟目标服务器...')
    target_thread = Thread(target=start_mock_target, daemon=True)
    target_thread.start()
    time.sleep(1)
    
    print('\n[步骤 2] 创建 webhook 端点...')
    create_response = requests.post(
        f'{BASE_URL}/api/endpoints',
        json={
            'name': '测试端点',
            'target_urls': [
                'http://localhost:5001/webhook1',
                'http://localhost:5001/webhook2'
            ],
            'enabled': True
        }
    )
    
    if create_response.status_code != 201:
        print(f'创建端点失败: {create_response.status_code} - {create_response.text}')
        return
    
    endpoint = create_response.json()
    print(f'端点创建成功!')
    print(f'  ID: {endpoint["id"]}')
    print(f'  端点 ID: {endpoint["endpoint_id"]}')
    print(f'  密钥: {endpoint["secret"]}')
    print(f'  接收 URL: {endpoint["receive_url"]}')
    
    print('\n[步骤 3] 获取所有端点列表...')
    list_response = requests.get(f'{BASE_URL}/api/endpoints')
    print(f'端点数量: {len(list_response.json())}')
    
    print('\n[步骤 4] 发送带签名的 webhook 请求...')
    payload = json.dumps({
        'event': 'test_event',
        'data': {
            'message': 'Hello Webhook Relay!',
            'timestamp': int(time.time())
        }
    })
    
    signature = create_signature(endpoint['secret'], payload)
    
    webhook_response = requests.post(
        endpoint['receive_url'],
        data=payload,
        headers={
            'Content-Type': 'application/json',
            'X-Webhook-Signature': signature
        }
    )
    
    print(f'响应状态码: {webhook_response.status_code}')
    print(f'响应内容: {webhook_response.json()}')
    
    if webhook_response.status_code != 202:
        print('Webhook 接收失败!')
        return
    
    request_id = webhook_response.json()['request_id']
    print(f'请求 ID: {request_id}')
    
    print('\n[步骤 5] 等待 Celery 任务执行...')
    time.sleep(3)
    
    print(f'\n[步骤 6] 验证目标服务器接收情况...')
    print(f'收到的 webhook 数量: {len(received_webhooks)}')
    for idx, wh in enumerate(received_webhooks):
        print(f'  {idx + 1}. {wh["target"]}: {wh["data"]["event"]}')
    
    print('\n[步骤 7] 查询转发日志...')
    logs_response = requests.get(f'{BASE_URL}/api/logs?endpoint_id={endpoint["endpoint_id"]}')
    logs = logs_response.json()
    
    print(f'日志记录数量: {len(logs)}')
    for log in logs:
        print(f'\n  请求 ID: {log["request_id"]}')
        print(f'  接收时间: {log["received_at"]}')
        print(f'  整体状态: {log["status"]}')
        print(f'  转发详情:')
        for detail in log['forward_details']:
            print(f'    - {detail["target_url"]}: {detail["status"]} '
                  f'(重试: {detail["retry_count"]}, 响应码: {detail["response_code"]})')
    
    print('\n[步骤 8] 测试签名验证失败...')
    bad_signature = create_signature('wrong-secret', payload)
    bad_response = requests.post(
        endpoint['receive_url'],
        data=payload,
        headers={
            'Content-Type': 'application/json',
            'X-Webhook-Signature': bad_signature
        }
    )
    print(f'错误签名响应: {bad_response.status_code} - {bad_response.json()}')
    
    print('\n[步骤 9] 测试禁用端点...')
    update_response = requests.put(
        f'{BASE_URL}/api/endpoints/{endpoint["id"]}',
        json={'enabled': False}
    )
    print(f'禁用端点响应: {update_response.status_code}')
    
    disabled_response = requests.post(
        endpoint['receive_url'],
        data=payload,
        headers={
            'Content-Type': 'application/json',
            'X-Webhook-Signature': signature
        }
    )
    print(f'禁用后发送 webhook 响应: {disabled_response.status_code}')
    
    print('\n[步骤 10] 删除测试端点...')
    delete_response = requests.delete(f'{BASE_URL}/api/endpoints/{endpoint["id"]}')
    print(f'删除端点响应: {delete_response.status_code}')
    
    print('\n' + '=' * 60)
    print('测试完成!')
    print('=' * 60)

if __name__ == '__main__':
    try:
        test_full_flow()
    except requests.exceptions.ConnectionError:
        print('\n错误: 无法连接到服务器!')
        print('请确保:')
        print('1. Redis 已启动')
        print('2. Celery worker 已启动 (celery -A app.celery worker --loglevel=info --pool=solo)')
        print('3. Flask 应用已启动 (python app.py)')
        print('4. 所有服务都在正确的端口上运行')
    except Exception as e:
        print(f'\n测试过程中发生错误: {e}')
        import traceback
        traceback.print_exc()
