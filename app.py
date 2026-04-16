import os
from datetime import datetime
from flask import Flask, request, jsonify
from flask_sqlalchemy import SQLAlchemy
from celery import Celery
import hmac
import hashlib
import json
import uuid

app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///webhook_relay.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-key')
app.config['CELERY_BROKER_URL'] = 'redis://localhost:6379/0'
app.config['CELERY_RESULT_BACKEND'] = 'redis://localhost:6379/0'

db = SQLAlchemy(app)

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

class WebhookEndpoint(db.Model):
    id = db.Column(db.String(36), primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    secret = db.Column(db.String(64), nullable=False)
    target_urls = db.Column(db.Text, nullable=False)
    enabled = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'secret': self.secret,
            'target_urls': json.loads(self.target_urls),
            'enabled': self.enabled,
            'created_at': self.created_at.isoformat(),
            'updated_at': self.updated_at.isoformat(),
            'receive_url': f'/webhook/{self.id}'
        }

class WebhookLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    endpoint_id = db.Column(db.String(36), db.ForeignKey('webhook_endpoint.id'), nullable=False)
    request_body = db.Column(db.Text, nullable=False)
    received_at = db.Column(db.DateTime, default=datetime.utcnow)
    status = db.Column(db.String(20), default='pending')
    retry_count = db.Column(db.Integer, default=0)
    target_results = db.Column(db.Text)

    def to_dict(self):
        return {
            'id': self.id,
            'endpoint_id': self.endpoint_id,
            'received_at': self.received_at.isoformat(),
            'status': self.status,
            'retry_count': self.retry_count,
            'target_results': json.loads(self.target_results) if self.target_results else []
        }

def update_log_results(log_id, result):
    log = WebhookLog.query.get(log_id)
    if log:
        results = json.loads(log.target_results) if log.target_results else []
        results.append(result)
        log.target_results = json.dumps(results)
        
        all_success = all(r.get('status') == 'success' for r in results)
        if all_success:
            log.status = 'success'
        else:
            has_retrying = any(r.get('status') == 'retrying' for r in results)
            if has_retrying:
                log.status = 'retrying'
            else:
                log.status = 'failed'
        
        db.session.commit()

@celery.task(bind=True, max_retries=5, name='app.forward_webhook')
def forward_webhook(self, log_id, target_url, request_body):
    import requests
    try:
        response = requests.post(
            target_url,
            data=request_body,
            headers={'Content-Type': 'application/json'},
            timeout=10
        )
        response.raise_for_status()
        result = {
            'target_url': target_url,
            'status': 'success',
            'status_code': response.status_code
        }
        update_log_results(log_id, result)
        return result
    except Exception as e:
        if self.request.retries < self.max_retries:
            retry_delay = 2 ** self.request.retries
            log = WebhookLog.query.get(log_id)
            if log:
                log.retry_count = max(log.retry_count, self.request.retries + 1)
                log.status = 'retrying'
                db.session.commit()
            raise self.retry(countdown=retry_delay)
        result = {
            'target_url': target_url,
            'status': 'failed',
            'error': str(e)
        }
        update_log_results(log_id, result)
        return result

def verify_signature(secret, request_body, signature):
    computed = hmac.new(
        secret.encode(),
        request_body,
        hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(computed, signature)

@app.route('/api/endpoints', methods=['POST'])
def create_endpoint():
    data = request.get_json()
    if not data or 'name' not in data or 'target_urls' not in data:
        return jsonify({'error': 'Missing required fields'}), 400
    
    endpoint_id = str(uuid.uuid4())
    secret = str(uuid.uuid4()).replace('-', '')
    
    endpoint = WebhookEndpoint(
        id=endpoint_id,
        name=data['name'],
        secret=secret,
        target_urls=json.dumps(data['target_urls']),
        enabled=data.get('enabled', True)
    )
    db.session.add(endpoint)
    db.session.commit()
    
    return jsonify(endpoint.to_dict()), 201

@app.route('/api/endpoints', methods=['GET'])
def list_endpoints():
    endpoints = WebhookEndpoint.query.all()
    return jsonify([e.to_dict() for e in endpoints])

@app.route('/api/endpoints/<endpoint_id>', methods=['GET'])
def get_endpoint(endpoint_id):
    endpoint = WebhookEndpoint.query.get_or_404(endpoint_id)
    return jsonify(endpoint.to_dict())

@app.route('/api/endpoints/<endpoint_id>', methods=['PUT'])
def update_endpoint(endpoint_id):
    endpoint = WebhookEndpoint.query.get_or_404(endpoint_id)
    data = request.get_json()
    
    if 'name' in data:
        endpoint.name = data['name']
    if 'target_urls' in data:
        endpoint.target_urls = json.dumps(data['target_urls'])
    if 'enabled' in data:
        endpoint.enabled = data['enabled']
    
    db.session.commit()
    return jsonify(endpoint.to_dict())

@app.route('/api/endpoints/<endpoint_id>', methods=['DELETE'])
def delete_endpoint(endpoint_id):
    endpoint = WebhookEndpoint.query.get_or_404(endpoint_id)
    db.session.delete(endpoint)
    db.session.commit()
    return '', 204

@app.route('/api/endpoints/<endpoint_id>/toggle', methods=['POST'])
def toggle_endpoint(endpoint_id):
    endpoint = WebhookEndpoint.query.get_or_404(endpoint_id)
    endpoint.enabled = not endpoint.enabled
    db.session.commit()
    return jsonify(endpoint.to_dict())

@app.route('/webhook/<endpoint_id>', methods=['POST'])
def receive_webhook(endpoint_id):
    endpoint = WebhookEndpoint.query.get(endpoint_id)
    if not endpoint or not endpoint.enabled:
        return jsonify({'error': 'Endpoint not found or disabled'}), 404
    
    signature = request.headers.get('X-Webhook-Signature')
    if not signature:
        return jsonify({'error': 'Missing signature'}), 401
    
    request_body = request.get_data()
    if not verify_signature(endpoint.secret, request_body, signature):
        return jsonify({'error': 'Invalid signature'}), 401
    
    log = WebhookLog(
        endpoint_id=endpoint_id,
        request_body=request_body.decode('utf-8'),
        status='processing',
        target_results=json.dumps([])
    )
    db.session.add(log)
    db.session.commit()
    
    target_urls = json.loads(endpoint.target_urls)
    for url in target_urls:
        forward_webhook.delay(log.id, url, request_body.decode('utf-8'))
    
    return jsonify({'status': 'accepted', 'log_id': log.id}), 202

@app.route('/api/logs', methods=['GET'])
def get_logs():
    endpoint_id = request.args.get('endpoint_id')
    start_time = request.args.get('start_time')
    end_time = request.args.get('end_time')
    
    query = WebhookLog.query
    
    if endpoint_id:
        query = query.filter_by(endpoint_id=endpoint_id)
    
    if start_time:
        query = query.filter(WebhookLog.received_at >= datetime.fromisoformat(start_time))
    
    if end_time:
        query = query.filter(WebhookLog.received_at <= datetime.fromisoformat(end_time))
    
    logs = query.order_by(WebhookLog.received_at.desc()).all()
    return jsonify([log.to_dict() for log in logs])

@app.route('/api/logs/<log_id>', methods=['GET'])
def get_log(log_id):
    log = WebhookLog.query.get_or_404(log_id)
    return jsonify(log.to_dict())

with app.app_context():
    db.create_all()

if __name__ == '__main__':
    app.run(debug=True, port=5000)