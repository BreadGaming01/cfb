from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
from models import User, ChatMessage

chat_bp = Blueprint('chat', __name__, url_prefix='/chat')

@chat_bp.route('/')
@login_required
def messages():
    users = User.get_all()
    return render_template('chat/messages.html', users=users)

@chat_bp.route('/<int:user_id>')
@login_required
def view_messages(user_id):
    other_user = User.get_by_id(user_id)
    if not other_user:
        flash('User not found', 'error')
        return redirect(url_for('chat.messages'))

    # Get conversation messages
    messages = ChatMessage.get_conversation(current_user.id, user_id)

    # Mark all messages from other user as read
    for message in messages:
        if message.sender_id == user_id and not message.is_read:
            message.mark_as_read()

    return render_template('chat/messages.html', 
                         users=User.get_all(),
                         other_user=other_user,
                         messages=messages)

@chat_bp.route('/<int:user_id>/send', methods=['POST'])
@login_required
def send_message(user_id):
    message_content = request.form.get('message')
    if not message_content:
        flash('Message cannot be empty', 'error')
        return redirect(url_for('chat.view_messages', user_id=user_id))

    # Create and save the message
    ChatMessage.create(
        sender_id=current_user.id,
        receiver_id=user_id,
        content=message_content
    )

    return redirect(url_for('chat.view_messages', user_id=user_id))