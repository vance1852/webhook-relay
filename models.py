from datetime import datetime
from extensions import db
import json

class WebhookEndpoint(db.Model):
    id = db.Column(db.String(36), primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    secret = db.Column(db.String(32), nullable=False)
    _target_urls = db.Column('target_urls', db.Text, nullable=False)
    enabled = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    @property
    def target_urls(self):
        return json.loads(self._target_urls)
    
    @target_urls.setter
    def target_urls(self, urls):
        self._target_urls = json.dumps(urls)

class WebhookRequest(db.Model):
    id = db.Column(db.String(36), primary_key=True)
    endpoint_id = db.Column(db.String(36), db.ForeignKey('webhook_endpoint.id'), nullable=False)
    request_body = db.Column(db.Text, nullable=False)
    received_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    endpoint = db.relationship('WebhookEndpoint', backref=db.backref('requests', lazy=True))

class ForwardResult(db.Model):
    id = db.Column(db.String(36), primary_key=True)
    request_id = db.Column(db.String(36), db.ForeignKey('webhook_request.id'), nullable=False)
    target_url = db.Column(db.String(500), nullable=False)
    status = db.Column(db.String(20), default='pending')
    retry_count = db.Column(db.Integer, default=0)
    response_status = db.Column(db.Integer)
    last_error = db.Column(db.Text)
    completed_at = db.Column(db.DateTime)
    
    request = db.relationship('WebhookRequest', backref=db.backref('forward_results', lazy=True))
