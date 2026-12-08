import json
import os
import logging
from typing import Dict, List, Optional, Any
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
import base64

logger = logging.getLogger(__name__)

class SecureJSONDB:
    def __init__(self, db_path: str = 'data/db.json'):
        self.db_path = db_path
        self._ensure_data_dir()

        # Generate or load encryption key
        self.key = self._get_or_create_key()
        self.fernet = Fernet(self.key)

        # Initialize database if it doesn't exist
        if not os.path.exists(self.db_path):
            logger.info("Initializing new database")
            self._write_encrypted({})

    def _ensure_data_dir(self):
        try:
            os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
            logger.info(f"Ensured data directory exists at {os.path.dirname(self.db_path)}")
        except Exception as e:
            logger.error(f"Failed to create data directory: {e}")
            raise

    def _get_or_create_key(self) -> bytes:
        key_file = 'data/.key'
        try:
            if os.path.exists(key_file):
                with open(key_file, 'rb') as f:
                    logger.info("Loading existing encryption key")
                    return f.read()

            # Generate a new key
            logger.info("Generating new encryption key")
            salt = os.urandom(16)
            kdf = PBKDF2HMAC(
                algorithm=hashes.SHA256(),
                length=32,
                salt=salt,
                iterations=100000,
            )
            key = base64.urlsafe_b64encode(kdf.derive(os.urandom(32)))

            # Save the key
            with open(key_file, 'wb') as f:
                f.write(key)
            return key
        except Exception as e:
            logger.error(f"Error handling encryption key: {e}")
            raise

    def _read_encrypted(self) -> Dict:
        try:
            if not os.path.exists(self.db_path):
                logger.info("Database file doesn't exist, returning empty dict")
                return {}

            with open(self.db_path, 'rb') as f:
                encrypted_data = f.read()
                if not encrypted_data:
                    logger.info("Empty database file, returning empty dict")
                    return {}
                decrypted_data = self.fernet.decrypt(encrypted_data)
                return json.loads(decrypted_data)
        except Exception as e:
            logger.error(f"Error reading database: {e}")
            raise

    def _write_encrypted(self, data: Dict) -> None:
        try:
            encrypted_data = self.fernet.encrypt(json.dumps(data).encode())
            with open(self.db_path, 'wb') as f:
                f.write(encrypted_data)
            logger.info("Successfully wrote to database")
        except Exception as e:
            logger.error(f"Error writing to database: {e}")
            raise

    def find_one(self, collection: str, query: Dict) -> Optional[Dict]:
        try:
            data = self._read_encrypted()
            collection_data = data.get(collection, [])

            for item in collection_data:
                if all(item.get(k) == v for k, v in query.items()):
                    return item
            return None
        except Exception as e:
            logger.error(f"Error in find_one operation: {e}")
            raise

    def find_all(self, collection: str, query: Optional[Dict] = None) -> List[Dict]:
        try:
            data = self._read_encrypted()
            collection_data = data.get(collection, [])

            if not query:
                return collection_data

            return [
                item for item in collection_data
                if all(item.get(k) == v for k, v in query.items())
            ]
        except Exception as e:
            logger.error(f"Error in find_all operation: {e}")
            raise

    def insert(self, collection: str, document: Dict) -> Dict:
        try:
            data = self._read_encrypted()

            if collection not in data:
                data[collection] = []

            # Auto-increment ID
            existing_ids = [doc.get('id', 0) for doc in data[collection]]
            next_id = max(existing_ids + [0]) + 1
            document['id'] = next_id

            data[collection].append(document)
            self._write_encrypted(data)
            logger.info(f"Successfully inserted document into {collection}")
            return document
        except Exception as e:
            logger.error(f"Error in insert operation: {e}")
            raise

db = SecureJSONDB()