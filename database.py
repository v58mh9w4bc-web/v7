import sqlite3
import json
from datetime import datetime
from typing import List, Optional, Dict, Any

class Database:
    def __init__(self, db_name: str = "bot_data_v2.db"):
        self.db_name = db_name
        self.init_db()
    
    def get_connection(self):
        return sqlite3.connect(self.db_name)
    
    def init_db(self):
        conn = self.get_connection()
        cursor = conn.cursor()
        
        # Таблица пользователей
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                last_name TEXT,
                city TEXT,
                last_seen TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Таблица сообщений
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_id INTEGER,
                city_verification TEXT,
                inactive_period INTEGER,
                message_type TEXT,
                message_content TEXT,
                file_id TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                is_sent BOOLEAN DEFAULT 0,
                FOREIGN KEY (sender_id) REFERENCES users (user_id)
            )
        ''')
        
        # Таблица получателей (обновлённая с попытками верификации)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS recipients (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                message_id INTEGER,
                recipient_id INTEGER,
                recipient_username TEXT,
                is_verified BOOLEAN DEFAULT 0,
                is_delivered BOOLEAN DEFAULT 0,
                verification_attempts INTEGER DEFAULT 0,
                is_cancelled BOOLEAN DEFAULT 0,
                delivered_at TIMESTAMP,
                FOREIGN KEY (message_id) REFERENCES messages (id)
            )
        ''')
        
        conn.commit()
        conn.close()
    
    def update_user(self, user_id: int, username: str = None, first_name: str = None, 
                   last_name: str = None, city: str = None):
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT INTO users (user_id, username, first_name, last_name, city, last_seen)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = COALESCE(?, username),
                first_name = COALESCE(?, first_name),
                last_name = COALESCE(?, last_name),
                city = COALESCE(?, city),
                last_seen = ?
        ''', (user_id, username, first_name, last_name, city, datetime.now(),
              username, first_name, last_name, city, datetime.now()))
        
        conn.commit()
        conn.close()
    
    def get_user(self, user_id: int) -> Optional[Dict]:
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('SELECT * FROM users WHERE user_id = ?', (user_id,))
        row = cursor.fetchone()
        conn.close()
        
        if row:
            return {
                'user_id': row[0],
                'username': row[1],
                'first_name': row[2],
                'last_name': row[3],
                'city': row[4],
                'last_seen': row[5]
            }
        return None
    
    def create_message(self, sender_id: int, city_verification: str, 
                      inactive_period: int, message_type: str, 
                      message_content: str = None, file_id: str = None) -> int:
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT INTO messages (sender_id, city_verification, inactive_period, 
                                message_type, message_content, file_id)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (sender_id, city_verification, inactive_period, message_type, 
              message_content, file_id))
        
        message_id = cursor.lastrowid
        conn.commit()
        conn.close()
        
        return message_id
    
    def add_recipients(self, message_id: int, recipients: List[Dict]):
        conn = self.get_connection()
        cursor = conn.cursor()
        
        for recipient in recipients:
            cursor.execute('''
                INSERT INTO recipients (message_id, recipient_id, recipient_username)
                VALUES (?, ?, ?)
            ''', (message_id, recipient.get('id'), recipient.get('username')))
        
        conn.commit()
        conn.close()
    
    def get_user_by_username(self, username: str) -> Optional[Dict]:
        """Получение пользователя по username"""
        conn = self.get_connection()
        cursor = conn.cursor()
        
        username = username.lstrip('@')
        
        cursor.execute('SELECT * FROM users WHERE username = ?', (username,))
        row = cursor.fetchone()
        conn.close()
        
        if row:
            return {
                'user_id': row[0],
                'username': row[1],
                'first_name': row[2],
                'last_name': row[3],
                'city': row[4],
                'last_seen': row[5]
            }
        return None
    
    def get_messages_by_sender(self, sender_id: int) -> List[Dict]:
        """Получение всех сообщений отправителя"""
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT m.*, 
                   COUNT(r.id) as total_recipients,
                   SUM(CASE WHEN r.is_delivered = 1 THEN 1 ELSE 0 END) as delivered_count
            FROM messages m
            LEFT JOIN recipients r ON m.id = r.message_id
            WHERE m.sender_id = ?
            GROUP BY m.id
            ORDER BY m.created_at DESC
        ''', (sender_id,))
        
        rows = cursor.fetchall()
        conn.close()
        
        messages = []
        for row in rows:
            messages.append({
                'id': row[0],
                'sender_id': row[1],
                'city_verification': row[2],
                'inactive_period': row[3],
                'message_type': row[4],
                'message_content': row[5],
                'file_id': row[6],
                'created_at': row[7],
                'is_sent': row[8],
                'total_recipients': row[9],
                'delivered_count': row[10]
            })
        
        return messages
    
    def get_received_messages(self, user_id: int, only_delivered: bool = False) -> List[Dict]:
        """Получение всех полученных сообщений пользователя"""
        conn = self.get_connection()
        cursor = conn.cursor()
        
        query = '''
            SELECT r.*, m.*, u.first_name, u.last_name, u.username
            FROM recipients r
            JOIN messages m ON r.message_id = m.id
            JOIN users u ON m.sender_id = u.user_id
            WHERE r.recipient_id = ?
        '''
        
        if only_delivered:
            query += ' AND r.is_delivered = 1'
        
        query += ' ORDER BY m.created_at DESC'
        
        cursor.execute(query, (user_id,))
        
        rows = cursor.fetchall()
        conn.close()
        
        messages = []
        for row in rows:
            messages.append({
                'recipient_record_id': row[0],
                'message_id': row[1],
                'recipient_id': row[2],
                'recipient_username': row[3],
                'is_verified': row[4],
                'is_delivered': row[5],
                'verification_attempts': row[6],
                'is_cancelled': row[7],
                'delivered_at': row[8],
                'sender_id': row[10],
                'city_verification': row[11],
                'inactive_period': row[12],
                'message_type': row[13],
                'message_content': row[14],
                'file_id': row[15],
                'created_at': row[16],
                'sender_first_name': row[18],
                'sender_last_name': row[19],
                'sender_username': row[20]
            })
        
        return messages
    
    def get_pending_messages(self) -> List[Dict]:
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT m.*, u.first_name, u.last_name, u.username, u.last_seen
            FROM messages m
            JOIN users u ON m.sender_id = u.user_id
            WHERE m.is_sent = 0
        ''')
        
        rows = cursor.fetchall()
        conn.close()
        
        messages = []
        for row in rows:
            messages.append({
                'id': row[0],
                'sender_id': row[1],
                'city_verification': row[2],
                'inactive_period': row[3],
                'message_type': row[4],
                'message_content': row[5],
                'file_id': row[6],
                'created_at': row[7],
                'sender_first_name': row[9],
                'sender_last_name': row[10],
                'sender_username': row[11],
                'last_seen': row[12]
            })
        
        return messages
    
    def get_message_recipients(self, message_id: int) -> List[Dict]:
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT * FROM recipients 
            WHERE message_id = ? AND is_delivered = 0 AND is_cancelled = 0
        ''', (message_id,))
        
        rows = cursor.fetchall()
        conn.close()
        
        recipients = []
        for row in rows:
            recipients.append({
                'id': row[0],
                'message_id': row[1],
                'recipient_id': row[2],
                'recipient_username': row[3],
                'is_verified': row[4],
                'is_delivered': row[5],
                'verification_attempts': row[6],
                'is_cancelled': row[7]
            })
        
        return recipients
    
    def increment_verification_attempts(self, recipient_id: int, message_id: int) -> int:
        """Увеличить счётчик попыток верификации и вернуть текущее значение"""
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            UPDATE recipients 
            SET verification_attempts = verification_attempts + 1
            WHERE recipient_id = ? AND message_id = ?
        ''', (recipient_id, message_id))
        
        cursor.execute('''
            SELECT verification_attempts FROM recipients
            WHERE recipient_id = ? AND message_id = ?
        ''', (recipient_id, message_id))
        
        attempts = cursor.fetchone()[0]
        conn.commit()
        conn.close()
        
        return attempts
    
    def cancel_message_for_recipient(self, recipient_id: int, message_id: int):
        """Отменить сообщение для получателя (после 5 неудачных попыток или по кнопке)"""
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            UPDATE recipients 
            SET is_cancelled = 1
            WHERE recipient_id = ? AND message_id = ?
        ''', (recipient_id, message_id))
        
        conn.commit()
        conn.close()
    
    def mark_recipient_verified(self, recipient_id: int, message_id: int):
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            UPDATE recipients 
            SET is_verified = 1 
            WHERE recipient_id = ? AND message_id = ?
        ''', (recipient_id, message_id))
        
        conn.commit()
        conn.close()
    
    def mark_recipient_delivered(self, recipient_id: int, message_id: int):
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            UPDATE recipients 
            SET is_delivered = 1, delivered_at = ?
            WHERE recipient_id = ? AND message_id = ?
        ''', (datetime.now(), recipient_id, message_id))
        
        conn.commit()
        conn.close()
    
    def mark_message_sent(self, message_id: int):
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            UPDATE messages SET is_sent = 1 WHERE id = ?
        ''', (message_id,))
        
        conn.commit()
        conn.close()
    
    def get_pending_verification(self, user_id: int) -> Optional[Dict]:
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT r.*, m.city_verification, m.sender_id, u.first_name, u.last_name
            FROM recipients r
            JOIN messages m ON r.message_id = m.id
            JOIN users u ON m.sender_id = u.user_id
            WHERE r.recipient_id = ? AND r.is_verified = 0 
                  AND r.is_delivered = 0 AND r.is_cancelled = 0
            LIMIT 1
        ''', (user_id,))
        
        row = cursor.fetchone()
        conn.close()
        
        if row:
            return {
                'recipient_record_id': row[0],
                'message_id': row[1],
                'recipient_id': row[2],
                'verification_attempts': row[6],
                'city_verification': row[9],
                'sender_id': row[10],
                'sender_first_name': row[11],
                'sender_last_name': row[12]
            }
        return None
    
    def get_message_by_id(self, message_id: int) -> Optional[Dict]:
        """Получить сообщение по ID"""
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT m.*, u.first_name, u.last_name, u.username
            FROM messages m
            JOIN users u ON m.sender_id = u.user_id
            WHERE m.id = ?
        ''', (message_id,))
        
        row = cursor.fetchone()
        conn.close()
        
        if row:
            return {
                'id': row[0],
                'sender_id': row[1],
                'city_verification': row[2],
                'inactive_period': row[3],
                'message_type': row[4],
                'message_content': row[5],
                'file_id': row[6],
                'created_at': row[7],
                'is_sent': row[8],
                'sender_first_name': row[9],
                'sender_last_name': row[10],
                'sender_username': row[11]
            }
        return None
