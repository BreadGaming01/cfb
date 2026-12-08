import os
import time
import logging
from typing import Optional
from tenacity import retry, stop_after_attempt, wait_exponential

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Initialize OpenAI client conditionally
openai_available = False
client = None

try:
    from openai import OpenAI, RateLimitError
    api_key = os.environ.get('OPENAI_API_KEY')
    if api_key:
        client = OpenAI(api_key=api_key)
        openai_available = True
    else:
        logger.warning("OPENAI_API_KEY not found in environment variables")
except ImportError:
    logger.warning("OpenAI package not available")
except Exception as e:
    logger.error(f"Error initializing OpenAI client: {e}")

@retry(wait=wait_exponential(min=1, max=10), stop=stop_after_attempt(3))
def get_ai_support_response(user_query: str) -> Optional[str]:
    """Get AI-generated response for user support queries with retry logic"""
    # If OpenAI is not available, provide helpful static responses
    if not openai_available or not client:
        logger.warning("OpenAI client not available for support response")
        
        # Keywords to match for providing useful static responses
        lower_query = user_query.lower()
        
        if any(word in lower_query for word in ['deposit', 'add money', 'fund']):
            return "To deposit money, go to the Banking section and click on 'Deposit'. You can add funds and they will be instantly credited to your account. If you have any issues, please contact our customer service team."
            
        elif any(word in lower_query for word in ['withdraw', 'take out', 'get money']):
            return "You can withdraw money from the Banking section by clicking 'Withdraw'. Enter the amount you wish to withdraw and confirm the transaction. The funds will be processed immediately."
            
        elif any(word in lower_query for word in ['transfer', 'send money']):
            return "To transfer money, go to Banking > Transfer. You can transfer by entering the recipient's account number, username, or scanning their QR code. Transfers are processed instantly."
            
        elif any(word in lower_query for word in ['stock', 'share', 'invest']):
            return "Our stock trading platform allows you to buy and sell shares instantly. Visit the Stocks section to see available stocks, check your portfolio, and make trades."
            
        elif any(word in lower_query for word in ['ticket', 'event', 'show']):
            return "Chaddi Fun Bank offers exclusive event tickets. Browse available tickets in the Tickets section, purchase them using your account balance, and receive a unique ticket code that will be validated at the event."
            
        elif any(word in lower_query for word in ['voucher', 'coupon', 'redeem', 'code']):
            return "To redeem a voucher, go to the Vouchers section and enter your voucher code. The amount will be instantly credited to your account balance."
            
        # Default response if no keywords match
        return "I'm here to help with banking, stocks, tickets, and marketplace services. For specific account assistance, please contact our customer service team or visit your nearest branch."
    
    try:
        # Create system message to set context
        system_message = """You are a helpful customer support agent for Chaddi Fun Bank, 
        a financial platform that offers banking, stock trading, and ticket marketplace services. 
        Be concise, friendly, and helpful. Only provide information about the platform's features 
        and general guidance. Never share specific user data or sensitive information."""

        # Create chat completion
        response = client.chat.completions.create(
            model="gpt-3.5-turbo",
            messages=[
                {"role": "system", "content": system_message},
                {"role": "user", "content": user_query}
            ],
            max_tokens=150,
            temperature=0.7
        )

        # Return the generated response
        return response.choices[0].message.content.strip()

    except Exception as e:
        if 'RateLimitError' in str(type(e)):
            logger.error(f"OpenAI API rate limit exceeded: {str(e)}")
            return "I'm currently experiencing high volume of requests. Please wait 30 seconds before trying again. Our AI support system has a usage limit to ensure fair access for all users."
        else:
            logger.error(f"Error getting AI response: {str(e)}")
            return "I apologize, but I'm having trouble understanding your request. Please try rephrasing your question or visit the Help section for common questions and answers."