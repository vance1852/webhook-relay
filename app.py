import os
import hmac
import hashlib
import uuid
from datetime import datetime, timedelta
from functools import wraps
from flask import Flask, request, jsonify
from flask_sqlalchemy import SQLAlchemy
from celery import Celery
import requests
from requests.exceptions import RequestException

app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///webhook_relay.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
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
    TaskBase = celery.Task
    class ContextTask(TaskBase):
        abstract = True
        def __call__(self, *args, **kwargs):
            with app.app_context():
                return TaskBase.__call__(self, *args, **kwargs)
    celery.Task = ContextTask
    return celery

celery = make_celery(app)

class Endpoint(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    endpoint_id = db.Column(db.String(36), unique=True, nullable=False)
    secret = db.Column(db.String(64), nullable=False)
    target_urls = db.Column(db.Text, nullable=False)
    enabled = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def get_target_urls(self):
        return self.target_urls.split(',') if self.target_urls else []

class WebhookRequest(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    endpoint_id = db.Column(db.String(36), nullable=False)
    request_body = db.Column(db.Text, nullable=False)
    received_at = db.Column(db.DateTime, default=datetime.utcnow)
    status = db.Column(db.String(20), default='pending')

class ForwardResult(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    request_id = db.Column(db.Integer, db.ForeignKey('webhook_request.id'), nullable=False)
    target_url = db.Column(db.String(500), nullable=False)
    status = db.Column(db.String(20), default='pending')
    retry_count = db.Column(db.Integer, default=0)
    response_code = db.Column(db.Integer)
    last_attempt_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

@celery.task(bind=True, max_retries=5, name='app.forward_webhook')
def forward_webhook(self, request_id, target_url, request_body):
    try:
        result = ForwardResult.query.filter_by(
            request_id=request_id, 
            target_url=target_url
        ).first()
        
        if not result:
            result = ForwardResult(
                request_id=request_id,
                target_url=target_url,
                status='pending'
            )
            db.session.add(result)
            db.session.commit()

        response = requests.post(
            target_url,
            data=request_body,
            headers={'Content-Type': 'application/json'},
            timeout=10
        )
        
        result.response_code = response.status_code
        result.last_attempt_at = datetime.utcnow()
        
        if response.status_code >= 200 and response.status_code < 300:
            result.status = 'success'
            db.session.commit()
        else:
            raise Exception(f'HTTP {response.status_code}')
            
    except Exception as e:
        result.status = 'retrying' if result.retry_count < 4 else 'failed'
        result.last_attempt_at = datetime.utcnow()
        db.session.commit()
        
        if result.retry_count < 4:
            result.retry_count += 1
            db.session.commit()
            countdown = 2 ** result.retry_count
            raise self.retry(exc=e, countdown=countdown)
        else:
            result.status = 'failed'
            db.session.commit()

@app.route('/api/endpoints', methods=['POST'])
def create_endpoint():
    data = request.get_json()
    if not data or 'name' not in data or 'target_urls' not in data:
        return jsonify({'error': 'name and target_urls are required'}), 400
    
    endpoint_id = str(uuid.uuid4())
    secret = os.urandom(32).hex()
    
    endpoint = Endpoint(
        name=data['name'],
        endpoint_id=endpoint_id,
        secret=secret,
        target_urls=','.join(data['target_urls']),
        enabled=data.get('enabled', True)
    )
    
    db.session.add(endpoint)
    db.session.commit()
    
    return jsonify({
        'id': endpoint.id,
        'name': endpoint.name,
        'endpoint_id': endpoint.endpoint_id,
        'secret': endpoint.secret,
        'receive_url': f'{request.host_url}webhook/{endpoint.endpoint_id}',
        'target_urls': endpoint.get_target_urls(),
        'enabled': endpoint.enabled,
        'created_at': endpoint.created_at.isoformat()
    }), 201

@app.route('/api/endpoints', methods=['GET'])
def list_endpoints():
    endpoints = Endpoint.query.all()
    return jsonify([{
        'id': ep.id,
        'name': ep.name,
        'endpoint_id': ep.endpoint_id,
        'receive_url': f'{request.host_url}webhook/{ep.endpoint_id}',
        'target_urls': ep.get_target_urls(),
        'enabled': ep.enabled,
        'created_at': ep.created_at.isoformat()
    } for ep in endpoints])

@app.route('/api/endpoints/<int:id>', methods=['GET'])
def get_endpoint(id):
    endpoint = Endpoint.query.get_or_404(id)
    return jsonify({
        'id': endpoint.id,
        'name': endpoint.name,
        'endpoint_id': endpoint.endpoint_id,
        'secret': endpoint.secret,
        'receive_url': f'{request.host_url}webhook/{endpoint.endpoint_id}',
        'target_urls': endpoint.get_target_urls(),
        'enabled': endpoint.enabled,
        'created_at': endpoint.created_at.isoformat()
    })

@app.route('/api/endpoints/<int:id>', methods=['PUT'])
def update_endpoint(id):
    endpoint = Endpoint.query.get_or_404(id)
    data = request.get_json()
    
    if 'name' in data:
        endpoint.name = data['name']
    if 'target_urls' in data:
        endpoint.target_urls = ','.join(data['target_urls'])
    if 'enabled' in data:
        endpoint.enabled = data['enabled']
    
    db.session.commit()
    return jsonify({
        'id': endpoint.id,
        'name': endpoint.name,
        'endpoint_id': endpoint.endpoint_id,
        'target_urls': endpoint.get_target_urls(),
        'enabled': endpoint.enabled
    })

@app.route('/api/endpoints/<int:id>', methods=['DELETE'])
def delete_endpoint(id):
    endpoint = Endpoint.query.get_or_404(id)
    db.session.delete(endpoint)
    db.session.commit()
    return '', 204

@app.route('/webhook/<endpoint_id>', methods=['POST'])
def receive_webhook(endpoint_id):
    endpoint = Endpoint.query.filter_by(endpoint_id=endpoint_id).first()
    if not endpoint:
        return jsonify({'error': 'Endpoint not found'}), 404
    
    if not endpoint.enabled:
        return jsonify({'error': 'Endpoint disabled'}), 403
    
    signature = request.headers.get('X-Webhook-Signature')
    if not signature:
        return jsonify({'error': 'Missing signature'}), 401
    
    request_body = request.get_data(as_text=True)
    expected_signature = hmac.new(
        endpoint.secret.encode(),
        request_body.encode(),
        hashlib.sha256
    ).hexdigest()
    
    if not hmac.compare_digest(signature, expected_signature):
        return jsonify({'error': 'Invalid signature'}), 401
    
    webhook_request = WebhookRequest(
        endpoint_id=endpoint_id,
        request_body=request_body,
        status='processing'
    )
    db.session.add(webhook_request)
    db.session.commit()
    
    for target_url in endpoint.get_target_urls():
        forward_webhook.delay(webhook_request.id, target_url, request_body)
    
    return jsonify({'status': 'accepted', 'request_id': webhook_request.id}), 202

@app.route('/api/logs', methods=['GET'])
def get_logs():
    endpoint_id = request.args.get('endpoint_id')
    start_time = request.args.get('start_time')
    end_time = request.args.get('end_time')
    
    query = WebhookRequest.query
    
    if endpoint_id:
        query = query.filter_by(endpoint_id=endpoint_id)
    
    if start_time:
        query = query.filter(WebhookRequest.received_at >= datetime.fromisoformat(start_time))
    
    if end_time:
        query = query.filter(WebhookRequest.received_at <= datetime.fromisoformat(end_time))
    
    requests = query.order_by(WebhookRequest.received_at.desc()).all()
    
    results = []
    for req in requests:
        forward_results = ForwardResult.query.filter_by(request_id=req.id).all()
        forward_details = []
        
        overall_status = 'success'
        for fr in forward_results:
            if fr.status == 'failed':
                overall_status = 'failed'
            elif fr.status == 'retrying' and overall_status != 'failed':
                overall_status = 'retrying'
            
            forward_details.append({
                'target_url': fr.target_url,
                'status': fr.status,
                'retry_count': fr.retry_count,
                'response_code': fr.response_code,
                'last_attempt_at': fr.last_attempt_at.isoformat() if fr.last_attempt_at else None
            })
        
        results.append({
            'request_id': req.id,
            'endpoint_id': req.endpoint_id,
            'received_at': req.received_at.isoformat(),
            'status': overall_status,
            'forward_details': forward_details
        })
    
    return jsonify(results)

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(debug=False)
