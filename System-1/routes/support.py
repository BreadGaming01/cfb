import os
from flask import Blueprint, render_template, jsonify, request
from flask_login import login_required, current_user
from utils.ai_support import get_ai_support_response, openai_available

support_bp = Blueprint('support', __name__, url_prefix='/support')

@support_bp.route('/')
@login_required
def support_chat():
    return render_template('support/chat.html', ai_available=openai_available)

@support_bp.route('/ask', methods=['POST'])
@login_required
def ask_support():
    payload = request.get_json(silent=True) or {}
    query = str(payload.get('query') or '').strip()
    if not query:
        return jsonify({'error': 'No query provided'}), 400
    if len(query) > 4000:
        return jsonify({'error': 'Query is too long'}), 400
        
    # Check if OpenAI API key is available in environment
    openai_api_key = os.environ.get('OPENAI_API_KEY')
    
    # If key is missing and user is asking about AI or the system not working
    lower_query = query.lower()
    if not openai_api_key and any(word in lower_query for word in ['ai', 'openai', 'chat', 'not working', 'broken']):
        setup_instructions = """
            The AI chat assistant requires an OpenAI API key to function. 
            
            To enable this feature:
            1. Get an API key from OpenAI (https://platform.openai.com)
            2. Ask a bank administrator to set the OPENAI_API_KEY secret
            3. Restart the application
            
            Until then, you'll receive pre-programmed responses based on keywords in your questions.
        """
        return jsonify({'response': setup_instructions})

    response = get_ai_support_response(query)
    if response:
        return jsonify({'response': response})
    return jsonify({'error': 'Failed to get response'}), 500
