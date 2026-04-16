import os
import hmac
import hashlib
import requests
import uuid
from datetime import datetime, timedelta
from flask import Flask, request, jsonify
from celery import Celery
from celery.exceptions import MaxRetriesExceededError
from functools import wraps
from extensions import db

app = Flask(__name__)

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///webhook_relay.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-key')
app.config['CELERY_BROKER_URL'] = 'redis://localhost:6379/0'
app.config['CELERY_RESULT_BACKEND'] = 'redis://localhost:6379/0'

db.init_app(app)

# 创建数据库表
with app.app_context():
    db.create_all()

def make_celery(app):
    celery = Celery(
        app.import_name,
        broker=app.config['CELERY_BROKER_URL'],
        backend=app.config['CELERY_RESULT_BACKEND']
    )
    celery.conf.update(app.config)
    
    class ContextTask(celery.Task):
        def __call__(self, *args, **kwargs):
            with app.app_context():
                return self.run(*args, **kwargs)
    
    celery.Task = ContextTask
    return celery

celery = make_celery(app)

def validate_json(*required_fields):
    def decorator(f):
        @wraps(f)
        def wrapped(*args, **kwargs):
            if not request.is_json:
                return jsonify({'error': 'Missing JSON in request'}), 400
            data = request.get_json()
            missing = [field for field in required_fields if field not in data]
            if missing:
                return jsonify({'error': f'Missing required fields: {", ".join(missing)}'}), 400
            return f(*args, **kwargs)
        return wrapped
    return decorator

@app.route('/api/endpoints', methods=['POST'])
@validate_json('name', 'target_urls')
def create_endpoint():
    from models import WebhookEndpoint
    data = request.get_json()
    name = data['name']
    target_urls = data['target_urls']
    enabled = data.get('enabled', True)
    
    if not isinstance(target_urls, list) or len(target_urls) == 0:
        return jsonify({'error': 'target_urls must be a non-empty list'}), 400
    
    endpoint_id = str(uuid.uuid4())
    secret = str(uuid.uuid4()).replace('-', '')
    
    endpoint = WebhookEndpoint(
        id=endpoint_id,
        name=name,
        secret=secret,
        target_urls=target_urls,
        enabled=enabled
    )
    db.session.add(endpoint)
    db.session.commit()
    
    receive_url = f"{request.host_url}webhook/{endpoint_id}"
    
    return jsonify({
        'id': endpoint_id,
        'name': name,
        'receive_url': receive_url,
        'secret': secret,
        'target_urls': target_urls,
        'enabled': enabled,
        'created_at': endpoint.created_at.isoformat()
    }), 201

@app.route('/api/endpoints', methods=['GET'])
def list_endpoints():
    from models import WebhookEndpoint
    endpoints = WebhookEndpoint.query.all()
    return jsonify([{
        'id': ep.id,
        'name': ep.name,
        'receive_url': f"{request.host_url}webhook/{ep.id}",
        'target_urls': ep.target_urls,
        'enabled': ep.enabled,
        'created_at': ep.created_at.isoformat(),
        'updated_at': ep.updated_at.isoformat()
    } for ep in endpoints])

@app.route('/api/endpoints/<endpoint_id>', methods=['GET'])
def get_endpoint(endpoint_id):
    from models import WebhookEndpoint
    endpoint = WebhookEndpoint.query.get(endpoint_id)
    if not endpoint:
        return jsonify({'error': 'Endpoint not found'}), 404
    
    return jsonify({
        'id': endpoint.id,
        'name': endpoint.name,
        'receive_url': f"{request.host_url}webhook/{endpoint.id}",
        'secret': endpoint.secret,
        'target_urls': endpoint.target_urls,
        'enabled': endpoint.enabled,
        'created_at': endpoint.created_at.isoformat(),
        'updated_at': endpoint.updated_at.isoformat()
    })

@app.route('/api/endpoints/<endpoint_id>', methods=['PUT'])
def update_endpoint(endpoint_id):
    from models import WebhookEndpoint
    endpoint = WebhookEndpoint.query.get(endpoint_id)
    if not endpoint:
        return jsonify({'error': 'Endpoint not found'}), 404
    
    data = request.get_json()
    
    if 'name' in data:
        endpoint.name = data['name']
    if 'target_urls' in data:
        target_urls = data['target_urls']
        if not isinstance(target_urls, list) or len(target_urls) == 0:
            return jsonify({'error': 'target_urls must be a non-empty list'}), 400
        endpoint.target_urls = target_urls
    if 'enabled' in data:
        endpoint.enabled = data['enabled']
    
    endpoint.updated_at = datetime.utcnow()
    db.session.commit()
    
    return jsonify({
        'id': endpoint.id,
        'name': endpoint.name,
        'receive_url': f"{request.host_url}webhook/{endpoint.id}",
        'secret': endpoint.secret,
        'target_urls': endpoint.target_urls,
        'enabled': endpoint.enabled,
        'created_at': endpoint.created_at.isoformat(),
        'updated_at': endpoint.updated_at.isoformat()
    })

@app.route('/api/endpoints/<endpoint_id>', methods=['DELETE'])
def delete_endpoint(endpoint_id):
    from models import WebhookEndpoint
    endpoint = WebhookEndpoint.query.get(endpoint_id)
    if not endpoint:
        return jsonify({'error': 'Endpoint not found'}), 404
    
    db.session.delete(endpoint)
    db.session.commit()
    
    return '', 204

@app.route('/webhook/<endpoint_id>', methods=['POST'])
def receive_webhook(endpoint_id):
    from models import WebhookEndpoint, WebhookRequest, ForwardResult
    endpoint = WebhookEndpoint.query.get(endpoint_id)
    if not endpoint or not endpoint.enabled:
        return '', 404
    
    signature = request.headers.get('X-Webhook-Signature', '')
    request_body = request.get_data()
    
    computed_signature = hmac.new(
        endpoint.secret.encode('utf-8'),
        request_body,
        hashlib.sha256
    ).hexdigest()
    
    if not hmac.compare_digest(computed_signature, signature):
        return jsonify({'error': 'Invalid signature'}), 401
    
    webhook_request = WebhookRequest(
        id=str(uuid.uuid4()),
        endpoint_id=endpoint_id,
        request_body=request_body.decode('utf-8'),
        received_at=datetime.utcnow()
    )
    db.session.add(webhook_request)
    db.session.commit()
    
    for target_url in endpoint.target_urls:
        forward_result = ForwardResult(
            id=str(uuid.uuid4()),
            request_id=webhook_request.id,
            target_url=target_url,
            status='pending',
            retry_count=0
        )
        db.session.add(forward_result)
        db.session.commit()
        
        forward_webhook.delay(
            forward_result_id=forward_result.id,
            target_url=target_url,
            request_body=request_body.decode('utf-8')
        )
    
    return '', 202

@celery.task(bind=True, max_retries=5)
def forward_webhook(self, forward_result_id, target_url, request_body):
    from models import ForwardResult
    try:
        forward_result = ForwardResult.query.get(forward_result_id)
        if not forward_result:
            return
        
        response = requests.post(
            target_url,
            data=request_body,
            headers={'Content-Type': 'application/json'},
            timeout=10
        )
        response.raise_for_status()
        
        forward_result.status = 'success'
        forward_result.response_status = response.status_code
        forward_result.completed_at = datetime.utcnow()
        db.session.commit()
        
    except Exception as e:
        forward_result.retry_count += 1
        forward_result.last_error = str(e)
        
        if forward_result.retry_count >= 5:
            forward_result.status = 'failed'
            forward_result.completed_at = datetime.utcnow()
            db.session.commit()
        else:
            forward_result.status = 'retrying'
            db.session.commit()
            retry_delay = 2 ** forward_result.retry_count
            raise self.retry(exc=e, countdown=retry_delay)

@app.route('/api/logs', methods=['GET'])
def get_logs():
    from models import WebhookRequest, ForwardResult
    endpoint_id = request.args.get('endpoint_id')
    start_time = request.args.get('start_time')
    end_time = request.args.get('end_time')
    
    query = WebhookRequest.query.order_by(WebhookRequest.received_at.desc())
    
    if endpoint_id:
        query = query.filter_by(endpoint_id=endpoint_id)
    
    if start_time:
        try:
            start_dt = datetime.fromisoformat(start_time)
            query = query.filter(WebhookRequest.received_at >= start_dt)
        except ValueError:
            return jsonify({'error': 'Invalid start_time format, use ISO 8601'}), 400
    
    if end_time:
        try:
            end_dt = datetime.fromisoformat(end_time)
            query = query.filter(WebhookRequest.received_at <= end_dt)
        except ValueError:
            return jsonify({'error': 'Invalid end_time format, use ISO 8601'}), 400
    
    page = int(request.args.get('page', 1))
    per_page = int(request.args.get('per_page', 20))
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    
    logs = []
    for req in pagination.items:
        forward_results = ForwardResult.query.filter_by(request_id=req.id).all()
        logs.append({
            'request_id': req.id,
            'endpoint_id': req.endpoint_id,
            'received_at': req.received_at.isoformat(),
            'request_body': req.request_body,
            'forward_results': [{
                'target_url': fr.target_url,
                'status': fr.status,
                'retry_count': fr.retry_count,
                'response_status': fr.response_status,
                'last_error': fr.last_error,
                'completed_at': fr.completed_at.isoformat() if fr.completed_at else None
            } for fr in forward_results]
        })
    
    return jsonify({
        'logs': logs,
        'total': pagination.total,
        'page': page,
        'per_page': per_page,
        'total_pages': pagination.pages
    })

if __name__ == '__main__':
    app.run(debug=False, host='0.0.0.0', port=5000)
