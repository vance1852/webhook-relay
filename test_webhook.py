import sys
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
    print('Webhook Relay Service Test')
    print('=' * 60)
    
    print('\n[Step 1] Starting test target server...')
    received_webhooks = create_test_target_server()
    print('[OK] Test target server started (http://localhost:5001)')
    
    print('\n[Step 2] Creating webhook endpoint...')
    create_response = requests.post(
        f'{BASE_URL}/api/endpoints',
        json={
            'name': 'Test Endpoint',
            'target_urls': [
                'http://localhost:5001/target1',
                'http://localhost:5001/target2'
            ],
            'enabled': True
        }
    )
    
    if create_response.status_code != 201:
        print(f'[FAIL] Create endpoint failed: {create_response.text}')
        return
    
    endpoint = create_response.json()
    print('[OK] Endpoint created successfully')
    print(f'  - ID: {endpoint["id"]}')
    print(f'  - Secret: {endpoint["secret"]}')
    print(f'  - Receive URL: {endpoint["receive_url"]}')
    print(f'  - Target URLs: {endpoint["target_urls"]}')
    
    print('\n[Step 3] Getting all endpoints...')
    list_response = requests.get(f'{BASE_URL}/api/endpoints')
    endpoints = list_response.json()
    print(f'[OK] Found {len(endpoints)} endpoints')
    
    print('\n[Step 4] Sending webhook with correct signature...')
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
        print(f'[OK] Webhook accepted, status code: {webhook_response.status_code}')
        log_id = webhook_response.json()['log_id']
        print(f'  - Log ID: {log_id}')
    else:
        print(f'[FAIL] Webhook send failed: {webhook_response.status_code} - {webhook_response.text}')
    
    print('\n[Step 5] Testing wrong signature...')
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
        print(f'[OK] Wrong signature correctly rejected, status code: {bad_response.status_code}')
    else:
        print(f'[FAIL] Wrong signature test failed: {bad_response.status_code}')
    
    print('\n[Step 6] Waiting for Celery tasks to execute...')
    time.sleep(3)
    
    print(f'\n[Step 7] Checking target server reception...')
    print(f'[OK] Target server received {len(received_webhooks)} webhooks')
    for idx, wh in enumerate(received_webhooks, 1):
        print(f'  {idx}. {wh["target"]}: {wh["data"]}')
    
    print('\n[Step 8] Querying logs...')
    logs_response = requests.get(f'{BASE_URL}/api/logs?endpoint_id={endpoint["id"]}')
    logs = logs_response.json()
    print(f'[OK] Found {len(logs)} log records')
    for log in logs:
        print(f'  - ID: {log["id"]}, Status: {log["status"]}, Retry: {log["retry_count"]}')
        print(f'    Received at: {log["received_at"]}')
        if log['target_results']:
            print(f'    Target results: {log["target_results"]}')
    
    print('\n[Step 9] Updating endpoint...')
    update_response = requests.put(
        f'{BASE_URL}/api/endpoints/{endpoint["id"]}',
        json={'name': 'Updated Test Endpoint', 'enabled': False}
    )
    if update_response.status_code == 200:
        updated = update_response.json()
        print(f'[OK] Endpoint updated: {updated["name"]}, Enabled: {updated["enabled"]}')
    
    print('\n[Step 10] Testing disabled endpoint...')
    disabled_response = requests.post(
        f'{BASE_URL}/webhook/{endpoint["id"]}',
        data=webhook_body,
        headers={
            'X-Webhook-Signature': signature,
            'Content-Type': 'application/json'
        }
    )
    if disabled_response.status_code == 404:
        print(f'[OK] Disabled endpoint correctly returned 404')
    
    print('\n[Step 11] Toggling endpoint back on...')
    toggle_response = requests.post(f'{BASE_URL}/api/endpoints/{endpoint["id"]}/toggle')
    if toggle_response.status_code == 200:
        toggled = toggle_response.json()
        print(f'[OK] Endpoint toggled, Enabled: {toggled["enabled"]}')
    
    print('\n[Step 12] Deleting endpoint...')
    delete_response = requests.delete(f'{BASE_URL}/api/endpoints/{endpoint["id"]}')
    if delete_response.status_code == 204:
        print(f'[OK] Endpoint deleted')
    
    print('\n' + '=' * 60)
    print('Test completed!')
    print('=' * 60)
    print('\nNotes:')
    print('1. Make sure Redis is running')
    print('2. Make sure Celery worker is started: celery -A app.celery worker --loglevel=info --pool=solo')
    print('3. Make sure Flask app is started: python app.py')

if __name__ == '__main__':
    try:
        test_webhook_relay()
    except requests.exceptions.ConnectionError:
        print('\n[FAIL] Cannot connect to server, please make sure:')
        print('  1. Flask app is running (python app.py)')
        print('  2. Redis is running')
        print('  3. Celery worker is started')
    except Exception as e:
        print(f'\n[FAIL] Test error: {e}')
        import traceback
        traceback.print_exc()