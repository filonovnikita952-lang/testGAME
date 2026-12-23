from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
import hashlib
import hmac
import html
import logging
import os
import random
import re
import secrets
import ast
import math
import difflib
import shutil
import smtplib
import ssl
import sys
from collections import defaultdict, deque
from email.message import EmailMessage
from threading import Lock
import time
from pathlib import Path
from typing import Optional
from uuid import uuid4

from flask import Flask, abort, send_file, flash, jsonify, redirect, render_template, request, session, url_for
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import inspect, text, func, Index
from sqlalchemy.orm import synonym, selectinload, joinedload, load_only
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename
from PIL import Image, UnidentifiedImageError
from database_options import engine_options
from drive_photos import ItemPhotoError, register as register_drive
import warnings
import json
from race_rules import RACES, normalize_race, race_bonuses
from retired_inventory import purge_retired_main_inventory
from armor_rules import BODY_PARTS, ARMOR_CLASSES, ARMOR_VARIABLES, DEFAULT_ARMOR_FORMULA, LEGACY_ARMOR_FORMULA, body_armor_contexts, definition_coverage

DEFAULT_DB_DIR = os.environ.get('DRA_DATA_DIR', os.path.join(os.path.dirname(__file__), 'instance'))
DEFAULT_DB_PATH = os.path.join(DEFAULT_DB_DIR, 'databaseDRA.db')


def ensure_database_directory() -> None:
    os.makedirs(DEFAULT_DB_DIR, exist_ok=True)


def build_database_uri() -> str:
    ensure_database_directory()
    return f"sqlite:///{DEFAULT_DB_PATH}"


def active_database_path() -> str:
    uri = app.config.get('SQLALCHEMY_DATABASE_URI', '')
    if uri.startswith('sqlite:///'):
        return uri[len('sqlite:///'):]
    return uri


app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = build_database_uri()
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['MAX_CONTENT_LENGTH'] = 3 * 1024 * 1024
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = engine_options(app.config['SQLALCHEMY_DATABASE_URI'])
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 3600
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'supersecretkey')

UPLOAD_SUBDIR = 'uploads'
RESET_DB_ENV = 'RESET_DB_ON_START'
INVENTORY_DEBUG_ENV = 'DEBUG_INVENTORY'
SHOP_DEBUG_ENV = 'DEBUG_SHOP'
DEBUG_GIVEID_ENV = 'DEBUG_GIVEID'
DEBUG_GIVEID_CHAT_ENV = 'DEBUG_GIVEID_CHAT'
DEBUG_WEAPON_AMMO_ENV = 'DEBUG_WEAPON_AMMO'
DEBUG_SKILLS_ENV = 'DEBUG_SKILLS'
INVENTORY_LOG_FILE = 'inventory_debug.log'
ADMIN_PANEL_SECURITY_CODE = 'S0987654321s'
ADMIN_PANEL_UNLOCK_SESSION_KEY = 'admin_panel_security_unlocked'
ALLOWED_IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp'}
ALLOWED_IMAGE_MIME_TYPES = {'image/jpeg', 'image/png', 'image/webp'}
AVATAR_UPLOAD_SUBDIR = 'avatars'
AVATAR_DEFAULT_FILENAMES = {'default.png', 'default_avatar.png'}
NICKNAME_REGEX = re.compile(r'^[A-Za-z0-9_-]{3,30}$')
NICKNAME_MAX_LENGTH = 30
PROFILE_DESCRIPTION_MAX_LENGTH = 1000
CHAT_MESSAGE_MAX_LENGTH = 1000
GENERIC_TEXT_MAX_LENGTH = 9999
GENERIC_NUMERIC_MAX = 9999
RULE_CARD_STYLES = {'terminal', 'parchment', 'stone'}
MAX_AVATAR_SIZE_BYTES = 2 * 1024 * 1024
BACKPACK_GRID_WIDTH = 8
BACKPACK_GRID_HEIGHT = 6
HANDS_GRID_WIDTH = 5
HANDS_GRID_HEIGHT = 3
DEFAULT_MAX_STACK = 20
DEFAULT_ATTRIBUTE_FORMULA = 'floor(sqrt(stat)) - 3'
ATTRIBUTE_STATS = ('str', 'dex', 'con', 'int', 'wis', 'cha')
CHARACTER_CLASSES = {
    'control',
    'creation',
    'mutation',
    'summoning',
    'psychic',
    '???',
}
CLASS_MOD_KI = {
    'control': 1,
    'creation': 1,
    'mutation': 0.5,
    'summoning': 2,
    'psychic': 1.5,
    '???': 0,
}
MASTERY_MIN = 1
MASTERY_MAX = 5
DEFAULT_MASTERY = 1
SKILL_CHECK_TIME_LIMIT = 30
SKILL_CHECK_PENDING_LIMIT = 30
SKILL_LEVEL_ORDER = ['BR', '0', '1', '2', '3', '4', '5', '6', '7']

ROLL_INVALID_MESSAGE = 'Невірний кидок'
CHARACTER_STAT_FORMULA_KEYS = {
    'armor_class': 'Armor Class',
    'max_hp': 'Max HP',
    'hp_head': 'HP Head',
    'hp_torso': 'HP Torso',
    'hp_belly': 'HP Belly',
    'hp_left_arm': 'HP Left Arm',
    'hp_right_arm': 'HP Right Arm',
    'hp_left_leg': 'HP Left Leg',
    'hp_right_leg': 'HP Right Leg',
}
CHARACTER_FORMULA_FIELD_MAP = {
    'armor_class': 'armor_class',
    'max_hp': 'hp_max',
    'hp_head': 'hp_head',
    'hp_torso': 'hp_torso',
    'hp_belly': 'hp_belly',
    'hp_left_arm': 'hp_left_arm',
    'hp_right_arm': 'hp_right_arm',
    'hp_left_leg': 'hp_left_leg',
    'hp_right_leg': 'hp_right_leg',
}
CHARACTER_FORMULA_ORDER = [
    'max_hp',
    'armor_class',
    'hp_head',
    'hp_torso',
    'hp_belly',
    'hp_left_arm',
    'hp_right_arm',
    'hp_left_leg',
    'hp_right_leg',
]


# Configuration (set via environment variables, never hardcode secrets):
# PythonAnywhere note:
#   Set these env vars in the WSGI file *before* importing this app, or load
#   a .env there (for example via python-dotenv). PythonAnywhere Free does not
#   provide a separate web UI env manager for all plans.
# - GMAIL_SMTP_USER: Gmail sender account (required for OTP email delivery)
# - GMAIL_SMTP_PASS: Google App Password for the sender account
# - GMAIL_SMTP_FROM_NAME: Optional display name for the From header
# - OTP_SECRET: secret key used to HMAC-hash OTP values before persistence
# - OTP_TTL_MINUTES: OTP validity window in minutes (default: 10)
# - OTP_MAX_ATTEMPTS: invalid attempts before lockout (default: 5)
# - OTP_LOCK_MINUTES: lockout duration in minutes (default: 15)
PENDING_SIGNUP_TTL_MINUTES = 30
OTP_TTL_MINUTES = int(os.environ.get('OTP_TTL_MINUTES', '10'))
OTP_MAX_ATTEMPTS = int(os.environ.get('OTP_MAX_ATTEMPTS', '5'))
OTP_LOCK_MINUTES = int(os.environ.get('OTP_LOCK_MINUTES', '15'))
SIGNUP_REQUEST_IP_LIMIT = 20
SIGNUP_REQUEST_EMAIL_LIMIT = 5
SIGNUP_VERIFY_IP_LIMIT = 30
SIGNUP_VERIFY_EMAIL_LIMIT = 10
EMAIL_REGEX = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
RATE_LIMIT_WINDOW_SECONDS = 60
GENERIC_SIGNUP_REQUEST_MESSAGE = 'If the email is valid, a code was sent.'
GENERIC_SIGNUP_VERIFY_ERROR = 'Invalid or expired code/session.'


class InMemoryRateLimiter:
    def __init__(self, window_seconds: int = RATE_LIMIT_WINDOW_SECONDS):
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def allow(self, key: str, limit: int) -> bool:
        now = time.time()
        with self._lock:
            cutoff = now - self.window_seconds
            if len(self._hits) >= 4096:
                for old_key in list(self._hits):
                    if not self._hits[old_key] or self._hits[old_key][-1] <= cutoff:
                        del self._hits[old_key]
                if key not in self._hits and len(self._hits) >= 4096:
                    return False
            queue = self._hits[key]
            cutoff = now - self.window_seconds
            while queue and queue[0] <= cutoff:
                queue.popleft()
            if len(queue) >= limit:
                return False
            queue.append(now)
            return True


signup_rate_limiter = InMemoryRateLimiter()


@dataclass
class ActiveSkillCheck:
    id: str
    lobby_id: int
    target_user_id: int
    difficulty: int
    required_successes: int
    max_failures: int
    status: str = 'pending'
    created_at: datetime = field(default_factory=datetime.utcnow)
    pending_until: Optional[datetime] = None
    started_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    successes: int = 0
    failures: int = 0
    result: Optional[str] = None


ACTIVE_SKILL_CHECKS: dict[int, ActiveSkillCheck] = {}


@dataclass
class ActiveShop:
    lobby_id: int
    owner_id: int
    container_id: str
    started_at: datetime = field(default_factory=datetime.utcnow)


ACTIVE_SHOPS: dict[int, ActiveShop] = {}
EQUIPMENT_GRIDS = {
    'equip_head': (3, 2),
    'equip_shirt': (3, 2),
    'equip_pants': (3, 2),
    'equip_armor': (3, 5),
    'equip_boots': (2, 2),
    'equip_back': (3, 3),
    'equip_amulet': (3, 3),
    'equip_belt': (2, 2),
    'equip_shield': (3, 3),
}
SPECIAL_GRIDS = {
    'slot_weapon_main': (5, 2),
}
CONTAINER_LABELS = {
    'hands': 'Hands',
    'equip_head': 'Head',
    'equip_shirt': 'Shirt',
    'equip_pants': 'Pants',
    'equip_armor': 'Armor',
    'equip_boots': 'Boots',
    'equip_back': 'Backpack Slot',
    'equip_amulet': 'Amulet',
    'equip_belt': 'Belt',
    'equip_shield': 'Shield',
    'slot_weapon_main': 'Ready Weapon',
}
CONTAINER_ALLOWED_TYPES = {
    'equip_head': {'head'},
    'equip_shirt': {'shirt'},
    'equip_pants': {'pants'},
    'equip_armor': {'armor'},
    'equip_boots': {'boots'},
    'equip_back': {'backpack'},
    'equip_amulet': {'amulet'},
    'equip_belt': {'belt'},
    'equip_shield': {'shield'},
    'slot_weapon_main': {'weapon'},
}
QUALITY_LEVELS = {'common', 'uncommon', 'epic', 'legendary', 'mythical'}
GRADE_LEVELS = {
    1: 'Жахливо',
    2: 'Погано',
    3: 'Нормально',
    4: 'Добре',
    5: 'Чудово',
    6: 'Шедевр',
}
DURABLE_ITEM_TYPES = {
    'weapon',
    'armor',
    'shield',
    'backpack',
    'head',
    'shirt',
    'pants',
    'boots',
    'amulet',
    'belt',
}


app.jinja_env.globals['race_options'] = RACES
app.jinja_env.globals['armor_body_parts'] = BODY_PARTS
db = SQLAlchemy(app)


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, 'request_id'):
            record.request_id = '-'
        return True


def _setup_giveid_logger() -> logging.Logger:
    logger = logging.getLogger('dra.giveid')
    logger.setLevel(logging.DEBUG)
    handler_exists = any(
        isinstance(handler, logging.StreamHandler) and handler.stream is sys.stderr
        for handler in logger.handlers
    )
    if not handler_exists:
        handler = logging.StreamHandler(sys.stderr)
        handler.setLevel(logging.DEBUG)
        formatter = logging.Formatter('%(asctime)s [%(levelname)s] [%(request_id)s] %(message)s')
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    if not any(isinstance(existing, RequestIdFilter) for existing in logger.filters):
        logger.addFilter(RequestIdFilter())
    logger.propagate = False
    return logger


def _setup_inventory_logger() -> logging.Logger:
    logger = logging.getLogger('inventory')
    logger.setLevel(logging.DEBUG)
    if not any(isinstance(handler, logging.FileHandler) for handler in logger.handlers):
        if os.environ.get(INVENTORY_DEBUG_ENV, '').strip() in {'1', 'true', 'yes'}:
            log_path = os.path.join(app.root_path, INVENTORY_LOG_FILE)
            handler = logging.FileHandler(log_path)
            handler.setLevel(logging.DEBUG)
            formatter = logging.Formatter('%(asctime)s [%(levelname)s] %(message)s')
            handler.setFormatter(formatter)
            logger.addHandler(handler)
    return logger


inventory_logger = _setup_inventory_logger()
giveid_logger = _setup_giveid_logger()


class User(db.Model):
    __tablename__ = 'userid'

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), nullable=False, unique=True)
    nickname = db.Column(db.String(30), nullable=False, unique=True)
    password = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(20), nullable=False, default='ACTIVE')
    userImage = db.Column(db.String(255), nullable=True)
    description = db.Column(db.Text, nullable=True)
    character_class = db.Column(db.String(20), nullable=False, default='???')
    is_admin = db.Column(db.Boolean, default=False)
    is_online = db.Column(db.Boolean, default=False)
    last_seen = db.Column(db.DateTime, default=datetime.utcnow)

    owned_lobbies = db.relationship('Lobby', back_populates='admin', cascade='all, delete-orphan')
    lobby_memberships = db.relationship('LobbyMember', back_populates='user', cascade='all, delete-orphan')


class PendingSignup(db.Model):
    __tablename__ = 'pending_signup'

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), nullable=False, unique=True)
    password_hash = db.Column(db.String(255), nullable=False)
    nickname = db.Column(db.String(30), nullable=False)
    is_admin_request = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    ip_address = db.Column(db.String(64), nullable=True)
    user_agent = db.Column(db.String(255), nullable=True)


class SignupOtp(db.Model):
    __tablename__ = 'signup_otp'
    __table_args__ = (
        db.Index('ix_signup_otp_email_created_at', 'email', 'created_at'),
        db.Index('ix_signup_otp_expires_at', 'expires_at'),
    )

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), nullable=False, index=True)
    otp_hash = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    used_at = db.Column(db.DateTime, nullable=True)
    attempt_count = db.Column(db.Integer, nullable=False, default=0)
    last_sent_at = db.Column(db.DateTime, nullable=False)
    lock_until = db.Column(db.DateTime, nullable=True)
    ip_address = db.Column(db.String(64), nullable=True)
    user_agent = db.Column(db.String(255), nullable=True)


class Lobby(db.Model):
    __tablename__ = 'lobby'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    access_key = db.Column(db.String(16), unique=True, nullable=False)
    admin_id = db.Column(db.Integer, db.ForeignKey('userid.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    admin = db.relationship('User', back_populates='owned_lobbies')
    members = db.relationship('LobbyMember', back_populates='lobby', cascade='all, delete-orphan')


class LobbyMember(db.Model):
    __tablename__ = 'lobby_member'

    id = db.Column(db.Integer, primary_key=True)
    lobby_id = db.Column(db.Integer, db.ForeignKey('lobby.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('userid.id'), nullable=False)
    role = db.Column(db.String(20), default='player')
    joined_at = db.Column(db.DateTime, default=datetime.utcnow)

    lobby = db.relationship('Lobby', back_populates='members')
    user = db.relationship('User', back_populates='lobby_memberships')


class ItemType(db.Model):
    __tablename__ = 'item_type'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(40), nullable=False, unique=True)
    stackable = db.Column(db.Boolean, default=False)
    max_amount = db.Column(db.Integer, nullable=False, default=DEFAULT_MAX_STACK)
    has_durability = db.Column(db.Boolean, default=False)
    usable = db.Column(db.Boolean, default=False)
    consumable = db.Column(db.Boolean, default=False)
    equip_rules = db.Column(db.Text, nullable=True)
    linked_weapon_type = db.Column(db.String(40), nullable=True)

    definitions = db.relationship('ItemDefinition', back_populates='item_type')


class ItemDefinition(db.Model):
    __tablename__ = 'item_definition'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text, nullable=False)
    image_path = db.Column('image', db.String(255), nullable=True)
    show_icon = db.Column(db.Boolean, nullable=False, default=False, server_default='0')
    photo_key = db.Column(db.String(32), nullable=True)
    w = db.Column('width', db.Integer, nullable=False, default=1)
    h = db.Column('height', db.Integer, nullable=False, default=1)
    weight = db.Column(db.Float, nullable=False, default=0)
    max_durability = db.Column(db.Integer, nullable=True)
    max_stack = db.Column(db.Integer, nullable=True)
    quality = db.Column(db.String(20), nullable=False, default='common')
    grade = db.Column(db.Integer, nullable=True)
    is_cloth = db.Column(db.Boolean, nullable=False, default=False)
    bag_width = db.Column(db.Integer, nullable=True)
    bag_height = db.Column(db.Integer, nullable=True)
    fast_w = db.Column(db.Integer, nullable=True)
    fast_h = db.Column(db.Integer, nullable=True)
    ammo_type = db.Column(db.String(120), nullable=True)
    armor_coverage = db.Column(db.Text, nullable=True)
    armor_ac = db.Column(db.Integer, nullable=True)
    armor_weight_class = db.Column(db.String(10), nullable=False, default='light')
    armor_class_part = db.Column(db.String(20), nullable=True)
    armor_class_min = db.Column(db.Integer, nullable=True)
    armor_class_max = db.Column(db.Integer, nullable=True)
    type_id = db.Column(db.Integer, db.ForeignKey('item_type.id'), nullable=False)

    item_type = db.relationship('ItemType', back_populates='definitions')
    instances = db.relationship('ItemInstance', back_populates='definition')


class ItemInstance(db.Model):
    __tablename__ = 'item_instance'
    __table_args__ = (Index('ix_item_instance_lookup', 'owner_id', 'lobby_id'),)

    id = db.Column(db.Integer, primary_key=True)
    lobby_id = db.Column(db.Integer, db.ForeignKey('lobby.id'), nullable=True)
    owner_id = db.Column(db.Integer, db.ForeignKey('userid.id'), nullable=False)
    template_id = db.Column('definition_id', db.Integer, db.ForeignKey('item_definition.id'), nullable=False)
    container_i = db.Column('container_id', db.String(40), nullable=False, default='hands')
    pos_x = db.Column(db.Integer, nullable=True)
    pos_y = db.Column(db.Integer, nullable=True)
    rotated = db.Column(db.Integer, nullable=False, default=0)
    str_current = db.Column('durability_current', db.Integer, nullable=True, default=None)
    amount = db.Column(db.Integer, nullable=False, default=1)
    custom_name = db.Column(db.String(120), nullable=True)
    custom_description = db.Column(db.Text, nullable=True)
    version = db.Column(db.Integer, nullable=False, default=1)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    definition = db.relationship('ItemDefinition', back_populates='instances')
    definition_id = synonym('template_id')
    durability_current = synonym('str_current')
    container_id = synonym('container_i')


@dataclass
class PlacementPreview:
    definition: ItemDefinition
    owner_id: int
    id: int = 0


class CharacterStats(db.Model):
    __tablename__ = 'character_stats'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('userid.id'), nullable=False, unique=True)
    strength = db.Column(db.Integer, nullable=False, default=10)
    hp_current = db.Column(db.Float, nullable=True)
    hp_max = db.Column(db.Float, nullable=True)
    mana_current = db.Column(db.Float, nullable=True)
    mana_max = db.Column(db.Float, nullable=True)
    ki_current = db.Column(db.Float, nullable=True)
    armor_class = db.Column(db.Float, nullable=True)
    hungry = db.Column(db.Float, nullable=True)
    hp_head = db.Column(db.Float, nullable=True)
    hp_torso = db.Column(db.Float, nullable=True)
    hp_belly = db.Column(db.Float, nullable=True)
    hp_left_arm = db.Column(db.Float, nullable=True)
    hp_right_arm = db.Column(db.Float, nullable=True)
    hp_left_leg = db.Column(db.Float, nullable=True)
    hp_right_leg = db.Column(db.Float, nullable=True)
    blood = db.Column(db.Float, nullable=True)
    reason = db.Column(db.Float, nullable=True)


class CharacterAttributes(db.Model):
    __tablename__ = 'character_attributes'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('userid.id'), nullable=False, unique=True)
    race = db.Column(db.String(40), nullable=True)
    debuffs = db.Column(db.Text, nullable=False, default='')
    diseases = db.Column(db.Text, nullable=False, default='')
    mastery = db.Column(db.Integer, nullable=False, default=DEFAULT_MASTERY)
    strength = db.Column(db.Integer, nullable=False, default=4)
    dexterity = db.Column(db.Integer, nullable=False, default=4)
    constitution = db.Column(db.Integer, nullable=False, default=4)
    intelligence = db.Column(db.Integer, nullable=False, default=4)
    wisdom = db.Column(db.Integer, nullable=False, default=4)
    charisma = db.Column(db.Integer, nullable=False, default=4)
    strength_prof = db.Column(db.Boolean, nullable=False, default=False)
    dexterity_prof = db.Column(db.Boolean, nullable=False, default=False)
    constitution_prof = db.Column(db.Boolean, nullable=False, default=False)
    intelligence_prof = db.Column(db.Boolean, nullable=False, default=False)
    wisdom_prof = db.Column(db.Boolean, nullable=False, default=False)
    charisma_prof = db.Column(db.Boolean, nullable=False, default=False)


class CharacterStatFormula(db.Model):
    __tablename__ = 'character_stat_formula'

    id = db.Column(db.Integer, primary_key=True)
    character_id = db.Column(db.Integer, db.ForeignKey('userid.id'), nullable=False)
    stat_key = db.Column(db.String(64), nullable=False)
    formula = db.Column(db.Text, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        db.UniqueConstraint('character_id', 'stat_key', name='uniq_character_stat_formula'),
    )


class CharacterFormula(db.Model):
    __tablename__ = 'character_formula'

    id = db.Column(db.Integer, primary_key=True)
    lobby_id = db.Column(db.Integer, db.ForeignKey('lobby.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('userid.id'), nullable=False)
    field_key = db.Column(db.String(64), nullable=False)
    formula = db.Column(db.Text, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        db.UniqueConstraint('lobby_id', 'user_id', 'field_key', name='uniq_character_formula'),
    )


class CharacterNote(db.Model):
    __tablename__ = 'character_notes'

    id = db.Column(db.Integer, primary_key=True)
    lobby_id = db.Column(db.Integer, db.ForeignKey('lobby.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('userid.id'), nullable=False)
    notes_text = db.Column(db.Text, nullable=False, default='')
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        db.UniqueConstraint('lobby_id', 'user_id', name='uniq_character_notes'),
    )


class AttributeFormula(db.Model):
    __tablename__ = 'attribute_formula'

    id = db.Column(db.Integer, primary_key=True)
    formula = db.Column(db.String(120), nullable=False, default=DEFAULT_ATTRIBUTE_FORMULA)


class ChatMessage(db.Model):
    __tablename__ = 'chat_message'
    __table_args__ = (Index('ix_chat_message_lookup', 'lobby_id', 'id'),)

    id = db.Column(db.Integer, primary_key=True)
    lobby_id = db.Column(db.Integer, db.ForeignKey('lobby.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('userid.id'), nullable=False)
    message = db.Column(db.Text, nullable=False)
    is_system = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    user = db.relationship('User')


class RuleCard(db.Model):
    __tablename__ = 'rule_card'

    id = db.Column(db.Integer, primary_key=True)
    category_id = db.Column(db.Integer, db.ForeignKey('rule_category.id'), nullable=True)
    title = db.Column(db.String(120), nullable=False)
    short_desc = db.Column(db.String(255), nullable=False)
    body = db.Column(db.Text, nullable=False)
    style = db.Column(db.String(20), nullable=False)
    sort_order = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class RuleCategory(db.Model):
    __tablename__ = 'rule_category'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False, unique=True)
    sort_order = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    cards = db.relationship(
        'RuleCard',
        backref='category',
        cascade='all, delete-orphan',
        order_by='RuleCard.sort_order.asc()',
    )


class SkillCategory(db.Model):
    __tablename__ = 'skill_category'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    sort_order = db.Column(db.Integer, nullable=True)

    subclasses = db.relationship(
        'SkillSubclass',
        back_populates='category',
        cascade='all, delete-orphan',
        order_by='SkillSubclass.sort_order.asc()',
    )


class SkillSubclass(db.Model):
    __tablename__ = 'skill_subclass'

    id = db.Column(db.Integer, primary_key=True)
    category_id = db.Column(db.Integer, db.ForeignKey('skill_category.id'), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    sort_order = db.Column(db.Integer, nullable=True)

    category = db.relationship('SkillCategory', back_populates='subclasses')
    branches = db.relationship(
        'SkillBranch',
        back_populates='subclass',
        cascade='all, delete-orphan',
        order_by='SkillBranch.sort_order.asc()',
    )


class SkillBranch(db.Model):
    __tablename__ = 'skill_branch'

    id = db.Column(db.Integer, primary_key=True)
    subclass_id = db.Column(db.Integer, db.ForeignKey('skill_subclass.id'), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    sort_order = db.Column(db.Integer, nullable=True)
    branch_index = db.Column(db.Integer, nullable=False)

    subclass = db.relationship('SkillSubclass', back_populates='branches')
    skills = db.relationship(
        'SkillDefinition',
        back_populates='branch',
        cascade='all, delete-orphan',
    )


class SkillDefinition(db.Model):
    __tablename__ = 'skill_definition'
    __table_args__ = (
        db.UniqueConstraint('branch_id', 'level_key', name='uq_skill_branch_level'),
        db.CheckConstraint("ability_type IN ('Passive', 'Active')", name='ck_skill_ability_type'),
        db.CheckConstraint("distance_type IN ('SELF', 'INT_METERS')", name='ck_skill_distance_type'),
    )

    id = db.Column(db.Integer, primary_key=True)
    branch_id = db.Column(db.Integer, db.ForeignKey('skill_branch.id'), nullable=False)
    level_key = db.Column(db.String(2), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    cost_int = db.Column(db.Integer, nullable=True)
    ability_type = db.Column(db.String(10), nullable=False, default='Passive')
    distance_type = db.Column(db.String(12), nullable=False, default='SELF')
    distance_int = db.Column(db.Integer, nullable=True)
    components = db.Column(db.Text, nullable=True)
    cast_time_seconds = db.Column(db.Integer, nullable=True)
    duration_seconds = db.Column(db.Integer, nullable=True)
    description = db.Column(db.Text, nullable=False, default='')
    is_enabled = db.Column(db.Boolean, default=True)

    branch = db.relationship('SkillBranch', back_populates='skills')
    requirements = db.relationship(
        'SkillRequirement',
        back_populates='skill',
        cascade='all, delete-orphan',
    )


class SkillRequirement(db.Model):
    __tablename__ = 'skill_requirement'

    id = db.Column(db.Integer, primary_key=True)
    skill_id = db.Column(db.Integer, db.ForeignKey('skill_definition.id'), nullable=False)
    req_type = db.Column(db.String(40), nullable=False, default='text')
    req_value = db.Column(db.Text, nullable=False)

    skill = db.relationship('SkillDefinition', back_populates='requirements')


class ProfileSkillState(db.Model):
    __tablename__ = 'profile_skill_state'
    __table_args__ = (
        db.UniqueConstraint('profile_id', 'skill_id', name='uq_profile_skill_state'),
    )

    id = db.Column(db.Integer, primary_key=True)
    profile_id = db.Column(db.Integer, db.ForeignKey('userid.id'), nullable=False)
    skill_id = db.Column(db.Integer, db.ForeignKey('skill_definition.id'), nullable=False)
    is_active = db.Column(db.Boolean, default=False, nullable=False)

def _sqlite_db_path(db_uri: str) -> Optional[str]:
    if not db_uri.startswith('sqlite:///'):
        return None
    path = db_uri[len('sqlite:///'):]
    return path or None


def _migrate_legacy_sqlite_db(target_path: str) -> None:
    if os.path.exists(target_path):
        return
    target_dir = os.path.dirname(target_path)
    if target_dir:
        os.makedirs(target_dir, exist_ok=True)
    legacy_candidates = [
        os.path.join(os.getcwd(), os.path.basename(target_path)),
        os.path.join(os.path.dirname(__file__), os.path.basename(target_path)),
    ]
    if DEFAULT_DB_PATH != target_path:
        legacy_candidates.append(DEFAULT_DB_PATH)
    for legacy_path in legacy_candidates:
        if legacy_path == target_path:
            continue
        if not os.path.exists(legacy_path):
            continue
        try:
            shutil.move(legacy_path, target_path)
            print(f"[DB] Migrated legacy SQLite DB from {legacy_path} to {target_path}")
        except OSError as exc:
            print(
                f"[DB] Failed to migrate legacy SQLite DB from {legacy_path} to {target_path}: {exc}"
            )
        return


def _ensure_user_columns():
    inspector = inspect(db.engine)
    if 'userid' in inspector.get_table_names():
        columns = {column['name'] for column in inspector.get_columns('userid')}
        if 'userImage' not in columns:
            db.session.execute(text('ALTER TABLE userid ADD COLUMN userImage VARCHAR(255)'))
            db.session.commit()
        if 'is_online' not in columns:
            db.session.execute(text('ALTER TABLE userid ADD COLUMN is_online BOOLEAN DEFAULT 0'))
            db.session.commit()
        if 'last_seen' not in columns:
            db.session.execute(text('ALTER TABLE userid ADD COLUMN last_seen DATETIME'))
            db.session.commit()
        if 'character_class' not in columns:
            db.session.execute(text("ALTER TABLE userid ADD COLUMN character_class VARCHAR(20) DEFAULT '???'"))
            db.session.commit()
        db.session.execute(text("UPDATE userid SET character_class = '???' WHERE character_class IS NULL"))
        db.session.commit()


def _ensure_auth_columns_and_tables():
    inspector = inspect(db.engine)
    table_names = inspector.get_table_names()

    if 'userid' in table_names:
        columns = {column['name'] for column in inspector.get_columns('userid')}
        if 'status' not in columns:
            db.session.execute(text("ALTER TABLE userid ADD COLUMN status VARCHAR(20) DEFAULT 'ACTIVE'"))
            db.session.commit()
        db.session.execute(text("UPDATE userid SET status = 'ACTIVE' WHERE status IS NULL"))
        db.session.commit()

    if 'pending_signup' in table_names:
        columns = {column['name'] for column in inspector.get_columns('pending_signup')}
        if 'nickname' not in columns:
            db.session.execute(text("ALTER TABLE pending_signup ADD COLUMN nickname VARCHAR(30)"))
            db.session.commit()
        if 'is_admin_request' not in columns:
            db.session.execute(text("ALTER TABLE pending_signup ADD COLUMN is_admin_request BOOLEAN DEFAULT 0"))
            db.session.commit()

    if 'signup_otp' in table_names:
        columns = {column['name'] for column in inspector.get_columns('signup_otp')}
        if 'last_sent_at' not in columns:
            db.session.execute(text('ALTER TABLE signup_otp ADD COLUMN last_sent_at DATETIME'))
            db.session.commit()
            db.session.execute(text('UPDATE signup_otp SET last_sent_at = created_at WHERE last_sent_at IS NULL'))
            db.session.commit()
        if 'attempt_count' not in columns:
            db.session.execute(text('ALTER TABLE signup_otp ADD COLUMN attempt_count INTEGER DEFAULT 0'))
            db.session.commit()
        if 'lock_until' not in columns:
            db.session.execute(text('ALTER TABLE signup_otp ADD COLUMN lock_until DATETIME'))
            db.session.commit()
        if 'ip_address' not in columns:
            db.session.execute(text('ALTER TABLE signup_otp ADD COLUMN ip_address VARCHAR(64)'))
            db.session.commit()
        if 'user_agent' not in columns:
            db.session.execute(text('ALTER TABLE signup_otp ADD COLUMN user_agent VARCHAR(255)'))
            db.session.commit()


def cleanup_expired_pending_signups() -> None:
    now = datetime.utcnow()
    PendingSignup.query.filter(PendingSignup.expires_at <= now).delete(synchronize_session=False)
    db.session.commit()


def _ensure_signup_otp_schema() -> None:
    inspector = inspect(db.engine)
    table_names = inspector.get_table_names()
    if 'signup_otp' not in table_names:
        return

    index_names = {index['name'] for index in inspector.get_indexes('signup_otp')}
    if 'ix_signup_otp_email_created_at' not in index_names:
        db.session.execute(text('CREATE INDEX IF NOT EXISTS ix_signup_otp_email_created_at ON signup_otp (email, created_at)'))
        db.session.commit()
    if 'ix_signup_otp_expires_at' not in index_names:
        db.session.execute(text('CREATE INDEX IF NOT EXISTS ix_signup_otp_expires_at ON signup_otp (expires_at)'))
        db.session.commit()


def _ensure_item_type_columns():
    inspector = inspect(db.engine)
    if 'item_type' in inspector.get_table_names():
        columns = {column['name'] for column in inspector.get_columns('item_type')}
        if 'stackable' not in columns:
            db.session.execute(text('ALTER TABLE item_type ADD COLUMN stackable BOOLEAN DEFAULT 0'))
            db.session.commit()
        if 'max_amount' not in columns:
            db.session.execute(text(f'ALTER TABLE item_type ADD COLUMN max_amount INTEGER DEFAULT {DEFAULT_MAX_STACK}'))
            db.session.commit()
        if 'has_durability' not in columns:
            db.session.execute(text('ALTER TABLE item_type ADD COLUMN has_durability BOOLEAN DEFAULT 0'))
            db.session.commit()
        if 'usable' not in columns:
            db.session.execute(text('ALTER TABLE item_type ADD COLUMN usable BOOLEAN DEFAULT 0'))
            db.session.commit()
        if 'consumable' not in columns:
            db.session.execute(text('ALTER TABLE item_type ADD COLUMN consumable BOOLEAN DEFAULT 0'))
            db.session.commit()
        if 'equip_rules' not in columns:
            db.session.execute(text('ALTER TABLE item_type ADD COLUMN equip_rules TEXT'))
            db.session.commit()
        if 'linked_weapon_type' not in columns:
            db.session.execute(text('ALTER TABLE item_type ADD COLUMN linked_weapon_type VARCHAR(40)'))
            db.session.commit()
        db.session.execute(text(
            f'UPDATE item_type SET max_amount = {DEFAULT_MAX_STACK} '
            'WHERE max_amount IS NULL OR max_amount < 1'
        ))
        db.session.commit()


def _ensure_item_definition_columns():
    inspector = inspect(db.engine)
    if 'item_definition' in inspector.get_table_names():
        columns = {column['name'] for column in inspector.get_columns('item_definition')}
        if 'show_icon' not in columns:
            db.session.execute(text('ALTER TABLE item_definition ADD COLUMN show_icon BOOLEAN NOT NULL DEFAULT 0'))
            db.session.commit()
        if 'photo_key' not in columns:
            db.session.execute(text('ALTER TABLE item_definition ADD COLUMN photo_key VARCHAR(32)'))
            db.session.commit()
        if 'is_cloth' not in columns:
            db.session.execute(text('ALTER TABLE item_definition ADD COLUMN is_cloth BOOLEAN DEFAULT 0'))
            print('[DB MIGRATION] Added item_definition.is_cloth', file=sys.stderr)
            db.session.commit()
        if 'bag_width' not in columns:
            db.session.execute(text('ALTER TABLE item_definition ADD COLUMN bag_width INTEGER'))
            print('[DB MIGRATION] Added item_definition.bag_width', file=sys.stderr)
            db.session.commit()
        if 'bag_height' not in columns:
            db.session.execute(text('ALTER TABLE item_definition ADD COLUMN bag_height INTEGER'))
            print('[DB MIGRATION] Added item_definition.bag_height', file=sys.stderr)
            db.session.commit()
        if 'fast_w' not in columns:
            db.session.execute(text('ALTER TABLE item_definition ADD COLUMN fast_w INTEGER'))
            print('[DB MIGRATION] Added item_definition.fast_w', file=sys.stderr)
            db.session.commit()
        if 'fast_h' not in columns:
            db.session.execute(text('ALTER TABLE item_definition ADD COLUMN fast_h INTEGER'))
            print('[DB MIGRATION] Added item_definition.fast_h', file=sys.stderr)
            db.session.commit()
        if 'max_stack' not in columns:
            db.session.execute(text('ALTER TABLE item_definition ADD COLUMN max_stack INTEGER'))
            print('[DB MIGRATION] Added item_definition.max_stack', file=sys.stderr)
            db.session.commit()
        if 'ammo_type' not in columns:
            db.session.execute(text('ALTER TABLE item_definition ADD COLUMN ammo_type TEXT'))
            print('[DB MIGRATION] Added item_definition.ammo_type', file=sys.stderr)
            db.session.commit()
        if 'armor_coverage' not in columns:
            db.session.execute(text('ALTER TABLE item_definition ADD COLUMN armor_coverage TEXT'))
            # Split the former shared torso/belly override once, during this migration.
            db.session.execute(text("""
                INSERT INTO character_formula (lobby_id, user_id, field_key, formula, updated_at)
                SELECT old.lobby_id, old.user_id, 'ac_belly', old.formula, old.updated_at
                FROM character_formula AS old
                WHERE old.field_key = 'ac_torso' AND NOT EXISTS (
                    SELECT 1 FROM character_formula AS existing
                    WHERE existing.lobby_id = old.lobby_id AND existing.user_id = old.user_id
                    AND existing.field_key = 'ac_belly'
                )
            """))
            db.session.commit()
        if 'armor_ac' not in columns:
            db.session.execute(text('ALTER TABLE item_definition ADD COLUMN armor_ac INTEGER'))
            db.session.commit()
        if 'armor_weight_class' not in columns:
            db.session.execute(text("ALTER TABLE item_definition ADD COLUMN armor_weight_class VARCHAR(10) NOT NULL DEFAULT 'light'"))
            db.session.commit()
        if 'armor_class_part' not in columns:
            db.session.execute(text('ALTER TABLE item_definition ADD COLUMN armor_class_part TEXT'))
            print('[DB MIGRATION] Added item_definition.armor_class_part', file=sys.stderr)
            db.session.commit()
        if 'armor_class_min' not in columns:
            db.session.execute(text('ALTER TABLE item_definition ADD COLUMN armor_class_min INTEGER'))
            print('[DB MIGRATION] Added item_definition.armor_class_min', file=sys.stderr)
            db.session.commit()
        if 'armor_class_max' not in columns:
            db.session.execute(text('ALTER TABLE item_definition ADD COLUMN armor_class_max INTEGER'))
            print('[DB MIGRATION] Added item_definition.armor_class_max', file=sys.stderr)
            db.session.commit()
        if 'grade' not in columns:
            db.session.execute(text('ALTER TABLE item_definition ADD COLUMN grade INTEGER'))
            print('[DB MIGRATION] Added item_definition.grade', file=sys.stderr)
            db.session.commit()
        db.session.execute(text(
            'UPDATE item_definition '
            'SET max_stack = ('
            'SELECT CASE '
            'WHEN item_type.stackable = 1 THEN item_type.max_amount '
            'ELSE 1 '
            'END '
            'FROM item_type '
            'WHERE item_type.id = item_definition.type_id'
            ') '
            'WHERE max_stack IS NULL'
        ))
        db.session.execute(text(
            'UPDATE item_definition '
            'SET max_stack = 1 '
            'WHERE max_stack IS NULL OR max_stack < 1'
        ))
        db.session.commit()
        if 'max_durability' in columns:
            result = db.session.execute(text(
                'UPDATE item_definition '
                'SET max_durability = 1 '
                'WHERE (max_durability IS NULL OR max_durability < 1) '
                'AND type_id IN (SELECT id FROM item_type WHERE name = "weapon")'
            ))
            db.session.commit()
            if result.rowcount:
                print(
                    f'[DB MIGRATION] Updated weapon max_durability for {result.rowcount} rows.',
                    file=sys.stderr,
                )


def _ensure_character_stats_columns():
    inspector = inspect(db.engine)
    if 'character_stats' in inspector.get_table_names():
        columns = {column['name'] for column in inspector.get_columns('character_stats')}
        if 'hp_current' not in columns:
            db.session.execute(text('ALTER TABLE character_stats ADD COLUMN hp_current INTEGER'))
            db.session.commit()
        if 'hp_max' not in columns:
            db.session.execute(text('ALTER TABLE character_stats ADD COLUMN hp_max INTEGER'))
            db.session.commit()
        if 'mana_current' not in columns:
            db.session.execute(text('ALTER TABLE character_stats ADD COLUMN mana_current INTEGER'))
            db.session.commit()
        if 'mana_max' not in columns:
            db.session.execute(text('ALTER TABLE character_stats ADD COLUMN mana_max INTEGER'))
            db.session.commit()
        if 'ki_current' not in columns:
            db.session.execute(text('ALTER TABLE character_stats ADD COLUMN ki_current INTEGER'))
            db.session.commit()
        if 'armor_class' not in columns:
            db.session.execute(text('ALTER TABLE character_stats ADD COLUMN armor_class INTEGER'))
            db.session.commit()
        if 'hungry' not in columns:
            db.session.execute(text('ALTER TABLE character_stats ADD COLUMN hungry INTEGER'))
            db.session.commit()
        if 'hp_head' not in columns:
            db.session.execute(text('ALTER TABLE character_stats ADD COLUMN hp_head REAL'))
            db.session.commit()
        if 'hp_torso' not in columns:
            db.session.execute(text('ALTER TABLE character_stats ADD COLUMN hp_torso REAL'))
            db.session.commit()
        if 'hp_belly' not in columns:
            db.session.execute(text('ALTER TABLE character_stats ADD COLUMN hp_belly REAL'))
            db.session.commit()
        if 'hp_left_arm' not in columns:
            db.session.execute(text('ALTER TABLE character_stats ADD COLUMN hp_left_arm REAL'))
            db.session.commit()
        if 'hp_right_arm' not in columns:
            db.session.execute(text('ALTER TABLE character_stats ADD COLUMN hp_right_arm REAL'))
            db.session.commit()
        if 'hp_left_leg' not in columns:
            db.session.execute(text('ALTER TABLE character_stats ADD COLUMN hp_left_leg REAL'))
            db.session.commit()
        if 'hp_right_leg' not in columns:
            db.session.execute(text('ALTER TABLE character_stats ADD COLUMN hp_right_leg REAL'))
            db.session.commit()
        if 'blood' not in columns:
            db.session.execute(text('ALTER TABLE character_stats ADD COLUMN blood REAL'))
            db.session.commit()
        if 'reason' not in columns:
            db.session.execute(text('ALTER TABLE character_stats ADD COLUMN reason REAL'))
            db.session.commit()


def _ensure_character_attributes_columns():
    inspector = inspect(db.engine)
    if 'character_attributes' in inspector.get_table_names():
        columns = {column['name'] for column in inspector.get_columns('character_attributes')}
        for field_name in ('debuffs', 'diseases'):
            if field_name not in columns:
                db.session.execute(text(f"ALTER TABLE character_attributes ADD COLUMN {field_name} TEXT NOT NULL DEFAULT ''"))
                db.session.commit()
        if 'race' not in columns:
            db.session.execute(text('ALTER TABLE character_attributes ADD COLUMN race VARCHAR(40)'))
            db.session.commit()
        if 'mastery' not in columns:
            db.session.execute(text('ALTER TABLE character_attributes ADD COLUMN mastery INTEGER DEFAULT 2'))
            db.session.commit()


def _ensure_rule_schema():
    inspector = inspect(db.engine)
    table_names = inspector.get_table_names()
    if 'rule_category' in table_names:
        columns = {column['name'] for column in inspector.get_columns('rule_category')}
        if 'sort_order' not in columns:
            db.session.execute(text('ALTER TABLE rule_category ADD COLUMN sort_order INTEGER'))
            db.session.commit()
        if 'created_at' not in columns:
            db.session.execute(text('ALTER TABLE rule_category ADD COLUMN created_at DATETIME'))
            db.session.commit()
        if 'updated_at' not in columns:
            db.session.execute(text('ALTER TABLE rule_category ADD COLUMN updated_at DATETIME'))
            db.session.commit()
    if 'rule_card' in table_names:
        columns = {column['name'] for column in inspector.get_columns('rule_card')}
        if 'category_id' not in columns:
            db.session.execute(text('ALTER TABLE rule_card ADD COLUMN category_id INTEGER'))
            db.session.commit()
        if 'sort_order' not in columns:
            db.session.execute(text('ALTER TABLE rule_card ADD COLUMN sort_order INTEGER'))
            db.session.commit()

    default_category = RuleCategory.query.order_by(RuleCategory.sort_order.asc()).first()
    if not default_category:
        default_category = RuleCategory(name='Загальні правила', sort_order=1)
        db.session.add(default_category)
        db.session.commit()

    categories = RuleCategory.query.order_by(RuleCategory.sort_order.asc(), RuleCategory.id.asc()).all()
    for index, category in enumerate(categories, start=1):
        if category.sort_order != index:
            category.sort_order = index
    db.session.commit()

    cards_missing_category = RuleCard.query.filter(RuleCard.category_id.is_(None)).order_by(
        RuleCard.created_at.asc(),
        RuleCard.id.asc(),
    ).all()
    if cards_missing_category:
        next_order = (
            db.session.query(func.max(RuleCard.sort_order))
            .filter(RuleCard.category_id == default_category.id)
            .scalar()
        )
        next_order = (next_order or 0) + 1
        for card in cards_missing_category:
            card.category_id = default_category.id
            card.sort_order = next_order
            next_order += 1
        db.session.commit()

    for category in RuleCategory.query.all():
        cards = RuleCard.query.filter_by(category_id=category.id).order_by(
            RuleCard.sort_order.asc(),
            RuleCard.id.asc(),
        ).all()
        next_order = 1
        for card in cards:
            if card.sort_order != next_order:
                card.sort_order = next_order
            next_order += 1
    db.session.commit()


def ensure_attribute_formula() -> AttributeFormula:
    formula = AttributeFormula.query.first()
    if not formula:
        formula = AttributeFormula(formula=DEFAULT_ATTRIBUTE_FORMULA)
        db.session.add(formula)
        db.session.commit()
    return formula


def initialize_database():
    db.create_all()
    for table in (ItemInstance.__table__, ChatMessage.__table__):
        for index in table.indexes:
            index.create(db.engine, checkfirst=True)
    _ensure_user_columns()
    _ensure_auth_columns_and_tables()
    _ensure_signup_otp_schema()
    _ensure_item_type_columns()
    _ensure_item_definition_columns()
    _ensure_character_stats_columns()
    _ensure_character_attributes_columns()
    _ensure_rule_schema()
    removed = purge_retired_main_inventory(db, ItemInstance)
    if removed:
        app.logger.warning('Removed %s items from retired base inventory (including owned contents)', removed)
    ensure_attribute_formula()


def initialize_database_if_ready() -> None:
    db_uri = app.config['SQLALCHEMY_DATABASE_URI']
    sqlite_path = _sqlite_db_path(db_uri)
    if sqlite_path:
        abs_path = os.path.abspath(sqlite_path)
        _migrate_legacy_sqlite_db(abs_path)
        exists = os.path.exists(abs_path)
        print(f"[DB] SQLite path: {abs_path} (exists={exists})")
        if not exists:
            print('[DB] SQLite file missing; skipping automatic initialization.')
            return
    else:
        print(f"[DB] Database URI: {db_uri} (non-sqlite)")
    initialize_database()


with app.app_context():
    initialize_database_if_ready()


@dataclass
class CurrentUser:
    user: User


class AuthError(Exception):
    pass


class OtpDeliveryError(Exception):
    pass


def _otp_secret() -> str:
    return os.environ.get('OTP_SECRET', '').strip()


def _gmail_from_name() -> str:
    return (os.environ.get('GMAIL_SMTP_FROM_NAME') or 'DRA App').strip() or 'DRA App'


def _gmail_smtp_user() -> str:
    return os.environ.get('GMAIL_SMTP_USER', '').strip()


def _gmail_smtp_pass() -> str:
    return os.environ.get('GMAIL_SMTP_PASS', '').strip()


def _client_ip() -> str:
    forwarded_for = request.headers.get('X-Forwarded-For', '').split(',')[0].strip()
    return forwarded_for or request.remote_addr or 'unknown'


def _is_valid_email(email: str) -> bool:
    return bool(EMAIL_REGEX.match(email))


def _password_is_valid(password: str) -> bool:
    return len(password) >= 8


def _generic_signup_error(message: str = 'Unable to process signup right now. Please try again.'):
    return jsonify({'ok': False, 'message': message}), 400


def generate_otp_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_otp(email: str, otp: str, secret: str) -> str:
    payload = f"{email}:{otp}".encode('utf-8')
    return hmac.new(secret.encode('utf-8'), payload, hashlib.sha256).hexdigest()


def verify_otp_hash(email: str, otp: str, stored_hash: str, secret: str) -> bool:
    expected = hash_otp(email, otp, secret)
    return hmac.compare_digest(expected, stored_hash)


def is_expired(expires_at: datetime) -> bool:
    return datetime.utcnow() >= expires_at


def cleanup_expired_otps() -> None:
    now = datetime.utcnow()
    SignupOtp.query.filter(SignupOtp.expires_at <= now).delete(synchronize_session=False)
    SignupOtp.query.filter(
        SignupOtp.used_at.isnot(None),
        SignupOtp.used_at <= now - timedelta(days=1),
    ).delete(synchronize_session=False)
    db.session.commit()


def _send_signup_otp_email(email: str, otp: str, ttl_minutes: int) -> None:
    smtp_user = _gmail_smtp_user()
    smtp_pass = _gmail_smtp_pass()
    if not smtp_user or not smtp_pass:
        raise OtpDeliveryError('SMTP credentials are not configured')

    message = EmailMessage()
    message['From'] = f"{_gmail_from_name()} <{smtp_user}>"
    message['To'] = email
    message['Subject'] = 'Your verification code'
    message.set_content(
        f"Your verification code is: {otp}\n"
        f"It expires in {ttl_minutes} minutes.\n"
        "If you did not request this code, ignore this email."
    )

    tls_context = ssl.create_default_context()
    try:
        with smtplib.SMTP('smtp.gmail.com', 587, timeout=15) as server:
            server.ehlo()
            server.starttls(context=tls_context)
            server.ehlo()
            server.login(smtp_user, smtp_pass)
            server.send_message(message)
        app.logger.info('OTP email sent for signup: email=%s', email)
        return
    except (smtplib.SMTPException, OSError) as exc_587:
        app.logger.warning('OTP send on SMTP 587 failed for email=%s: %s', email, exc_587)

    try:
        with smtplib.SMTP_SSL('smtp.gmail.com', 465, timeout=15, context=tls_context) as server:
            server.login(smtp_user, smtp_pass)
            server.send_message(message)
        app.logger.info('OTP email sent for signup: email=%s', email)
    except (smtplib.SMTPException, OSError) as exc_465:
        app.logger.error('OTP email delivery failed for email=%s: %s', email, exc_465)
        raise OtpDeliveryError('Failed to send OTP email') from exc_465


def _otp_request(email: str) -> tuple[bool, int]:
    cleanup_expired_otps()
    now = datetime.utcnow()
    latest = SignupOtp.query.filter_by(email=email).order_by(SignupOtp.created_at.desc()).first()

    if latest and latest.lock_until and latest.lock_until > now:
        app.logger.info('OTP request blocked by lockout: email=%s lock_until=%s', email, latest.lock_until)
        return False, 429

    secret = _otp_secret()
    if not secret:
        app.logger.error('OTP_SECRET is missing; unable to issue OTP for email=%s', email)
        return False, 503

    otp = generate_otp_code()
    otp_hash = hash_otp(email, otp, secret)

    try:
        _send_signup_otp_email(email, otp, OTP_TTL_MINUTES)
    except OtpDeliveryError as exc:
        app.logger.error('OTP delivery error for email=%s: %s', email, exc)
        return False, 503

    SignupOtp.query.filter(
        SignupOtp.email == email,
        SignupOtp.used_at.is_(None),
        SignupOtp.expires_at > now,
    ).update({'used_at': now}, synchronize_session=False)

    db.session.add(
        SignupOtp(
            email=email,
            otp_hash=otp_hash,
            created_at=now,
            expires_at=now + timedelta(minutes=OTP_TTL_MINUTES),
            last_sent_at=now,
            ip_address=_client_ip(),
            user_agent=(request.headers.get('User-Agent', '') or '')[:255],
        )
    )
    db.session.commit()
    app.logger.info('OTP issued for signup: email=%s', email)
    return True, 200


def _otp_verify(email: str, code: str) -> tuple[bool, int]:
    cleanup_expired_otps()
    now = datetime.utcnow()
    latest = SignupOtp.query.filter_by(email=email).order_by(SignupOtp.created_at.desc()).first()
    if not latest or latest.used_at is not None or is_expired(latest.expires_at):
        app.logger.info('OTP verify failed: email=%s reason=missing_or_expired', email)
        return False, 400

    if latest.lock_until and latest.lock_until > now:
        app.logger.info('OTP verify blocked by lockout: email=%s lock_until=%s', email, latest.lock_until)
        return False, 429

    secret = _otp_secret()
    if not secret:
        app.logger.error('OTP_SECRET is missing; unable to verify OTP for email=%s', email)
        return False, 503

    if not verify_otp_hash(email, code, latest.otp_hash, secret):
        latest.attempt_count += 1
        if latest.attempt_count >= OTP_MAX_ATTEMPTS:
            latest.lock_until = now + timedelta(minutes=OTP_LOCK_MINUTES)
            db.session.commit()
            app.logger.info(
                'OTP verify failed and locked: email=%s attempts=%s lock_until=%s',
                email,
                latest.attempt_count,
                latest.lock_until,
            )
            return False, 429
        db.session.commit()
        app.logger.info('OTP verify failed: email=%s attempts=%s', email, latest.attempt_count)
        return False, 400

    latest.used_at = now
    db.session.commit()
    app.logger.info('OTP verify success: email=%s', email)
    return True, 200


def _enforce_signup_rate_limits(email: str, verify: bool = False) -> Optional[tuple[dict, int]]:
    ip = _client_ip()
    ip_limit = SIGNUP_VERIFY_IP_LIMIT if verify else SIGNUP_REQUEST_IP_LIMIT
    email_limit = SIGNUP_VERIFY_EMAIL_LIMIT if verify else SIGNUP_REQUEST_EMAIL_LIMIT
    suffix = 'verify' if verify else 'request'
    if not signup_rate_limiter.allow(f'signup:{suffix}:ip:{ip}', ip_limit):
        return {'ok': False, 'message': 'Too many attempts, try later.'}, 429
    if not signup_rate_limiter.allow(f'signup:{suffix}:email:{email}', email_limit):
        return {'ok': False, 'message': 'Too many attempts, try later.'}, 429
    return None


def _upsert_pending_signup(email: str, nickname: str, password: str, admin_code: str) -> PendingSignup:
    now = datetime.utcnow()
    pending = PendingSignup.query.filter_by(email=email).first()
    if pending:
        pending.nickname = nickname
        pending.password_hash = generate_password_hash(password)
        pending.is_admin_request = admin_code == 'DRA-ADMIN-2024'
        pending.created_at = now
        pending.expires_at = now + timedelta(minutes=PENDING_SIGNUP_TTL_MINUTES)
        pending.ip_address = _client_ip()
        pending.user_agent = (request.headers.get('User-Agent', '') or '')[:255]
        db.session.commit()
        return pending

    pending = PendingSignup(
        email=email,
        nickname=nickname,
        password_hash=generate_password_hash(password),
        is_admin_request=admin_code == 'DRA-ADMIN-2024',
        created_at=now,
        expires_at=now + timedelta(minutes=PENDING_SIGNUP_TTL_MINUTES),
        ip_address=_client_ip(),
        user_agent=(request.headers.get('User-Agent', '') or '')[:255],
    )
    db.session.add(pending)
    db.session.commit()
    return pending


def _create_user_from_pending(pending: PendingSignup) -> Optional[User]:
    if User.query.filter_by(email=pending.email).first() or User.query.filter_by(nickname=pending.nickname).first():
        db.session.delete(pending)
        db.session.commit()
        return None

    new_user = User(
        email=pending.email,
        nickname=pending.nickname,
        password=pending.password_hash,
        status='ACTIVE',
        is_admin=pending.is_admin_request,
    )
    db.session.add(new_user)
    db.session.delete(pending)
    db.session.commit()
    return new_user


def normalize_static_path(path: Optional[str]) -> Optional[str]:
    if not path:
        return None
    if path.startswith('static/'):
        return path[len('static/'):]
    return path


@app.template_global()
def avatar_url(path):
    return url_for('static', filename=normalize_static_path(path))


@app.context_processor
def inject_helpers():
    return {
        'static_path': normalize_static_path,
        'item_photo_csrf': lambda: session.setdefault('item_photo_csrf', secrets.token_urlsafe()),
        'item_drive_enabled': 'drive_item_upload' in app.extensions,
        'is_user_online': is_user_online,
    }


def save_upload(file, subdir: str, filename_prefix: str) -> Optional[str]:
    if subdir != AVATAR_UPLOAD_SUBDIR or not file or not file.filename:
        return None
    folder = os.path.join(app.static_folder, UPLOAD_SUBDIR, AVATAR_UPLOAD_SUBDIR)
    os.makedirs(folder, exist_ok=True)
    name = f'{filename_prefix}_{uuid4().hex}.webp'
    destination = os.path.join(folder, name)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            file.stream.seek(0)
            with Image.open(file.stream) as image:
                if image.width * image.height > 4_000_000 or image.format not in {'JPEG', 'PNG', 'WEBP'}:
                    return None
                image.thumbnail((256, 256))
                image.convert('RGB').save(destination, 'WEBP', quality=80, method=2)
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        if os.path.isfile(destination):
            os.remove(destination)
        return None
    return f'{UPLOAD_SUBDIR}/{AVATAR_UPLOAD_SUBDIR}/{name}'


def normalize_user_image_path(path_str: Optional[str]) -> Optional[str]:
    if not path_str:
        return None
    normalized = path_str.strip().replace('\\', '/').lstrip('/')
    if normalized.startswith('static/'):
        normalized = normalized[len('static/'):]
    return normalized or None


def is_protected_avatar(path_str: Optional[str]) -> bool:
    normalized = normalize_user_image_path(path_str)
    if not normalized:
        return True
    if os.path.basename(normalized).lower() in AVATAR_DEFAULT_FILENAMES:
        return True
    return not normalized.startswith(f'{UPLOAD_SUBDIR}/{AVATAR_UPLOAD_SUBDIR}/')


def avatar_abs_path(path_str: Optional[str]) -> Optional[str]:
    if is_protected_avatar(path_str):
        return None
    normalized = normalize_user_image_path(path_str)
    if not normalized:
        return None
    allowed_dir = os.path.abspath(os.path.join(app.static_folder, UPLOAD_SUBDIR, AVATAR_UPLOAD_SUBDIR))
    candidate = os.path.realpath(os.path.join(app.static_folder, normalized))
    if not candidate.startswith(f'{allowed_dir}{os.sep}'):
        return None
    return candidate


def safe_delete_avatar_if_orphan(path_str: Optional[str], excluding_user_id: Optional[int] = None) -> None:
    normalized = normalize_user_image_path(path_str)
    abs_path = avatar_abs_path(normalized)
    if not normalized or not abs_path:
        return

    path_variants = {normalized, f'static/{normalized}'}
    normalized_column = func.ltrim(func.replace(func.trim(User.userImage), '\\', '/'), '/')
    query = User.query.filter(normalized_column.in_(path_variants))
    # Call only after commit (or rollback of a new upload). Never ignore live references.
    item_path = func.ltrim(func.replace(func.trim(ItemDefinition.image_path), '\\', '/'), '/')
    if query.first() is not None or ItemDefinition.query.filter(item_path.in_(path_variants)).first() is not None:
        return

    try:
        if os.path.isfile(abs_path):
            os.remove(abs_path)
    except OSError:
        app.logger.warning('Не вдалося видалити аватар %s', abs_path, exc_info=True)


def normalize_nickname(raw_nickname: str) -> str:
    return limit_text(raw_nickname, NICKNAME_MAX_LENGTH)


def validate_avatar_upload(file) -> Optional[str]:
    if not file or not file.filename:
        return None
    filename = secure_filename(file.filename)
    if not filename:
        return 'Некоректна назва файлу.'
    _, ext = os.path.splitext(filename)
    ext = ext.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        return 'Дозволені лише файли JPG, PNG або WEBP.'
    mimetype = (file.mimetype or '').lower()
    if mimetype and mimetype not in ALLOWED_IMAGE_MIME_TYPES:
        return 'Невірний тип файлу. Завантажте JPG, PNG або WEBP.'
    file.stream.seek(0, os.SEEK_END)
    size = file.stream.tell()
    file.stream.seek(0)
    if size > MAX_AVATAR_SIZE_BYTES:
        return 'Файл завеликий. Максимум 2MB.'
    return None


def clear_admin_session():
    for key in (ADMIN_PANEL_UNLOCK_SESSION_KEY, 'drive_state', 'drive_csrf', 'item_photo_csrf'):
        session.pop(key, None)


def current_user() -> Optional[User]:
    user_id = session.get('user_id')
    if not user_id:
        return None
    return User.query.get(user_id)


def is_user_online(user: User | None) -> bool:
    if not user or not user.last_seen:
        return False
    return datetime.utcnow() - user.last_seen <= timedelta(seconds=30)


@app.before_request
def update_last_seen():
    user = current_user()
    if user and (not user.last_seen or datetime.utcnow() - user.last_seen >= timedelta(seconds=15)):
        user.last_seen = datetime.utcnow()
        user.is_online = True
        db.session.commit()


@app.before_request
def require_lobby_membership():
    # Revoke access from already-open tabs and direct requests after a kick.
    lobby_id = (request.view_args or {}).get('lobby_id')
    if lobby_id is None or not request.path.startswith('/api/lobby/'):
        return None
    user = current_user()
    if user and not user.is_admin and not get_membership(user, lobby_id):
        return jsonify({'error': 'not_in_lobby', 'redirect_url': url_for('lobby_page')}), 403
    return None


def require_user() -> User:
    user = current_user()
    if not user:
        raise AuthError
    if not user.is_online:
        user.is_online = True
        db.session.commit()
    return user


def parse_int(
    value: Optional[str],
    default: int,
    minimum: int = 0,
    maximum: Optional[int] = None,
) -> int:
    try:
        parsed = int(value) if value is not None else default
    except (TypeError, ValueError):
        return default
    bounded = max(parsed, minimum)
    if maximum is not None:
        bounded = min(bounded, maximum)
    return bounded


def parse_optional_int(
    value: Optional[object],
    *,
    minimum: Optional[int] = None,
    maximum: Optional[int] = None,
) -> Optional[int]:
    if value is None or value == '':
        return None
    if isinstance(value, bool):
        raise ValueError('invalid')
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise ValueError('invalid')
    if minimum is not None:
        parsed = max(parsed, minimum)
    if maximum is not None:
        parsed = min(parsed, maximum)
    return parsed


def limit_text(value: Optional[object], max_length: int) -> str:
    text_value = str(value or '').strip()
    return text_value[:max_length]


def parse_bool(value: Optional[object], default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {'1', 'true', 'yes', 'y', 'on'}:
            return True
        if normalized in {'0', 'false', 'no', 'n', 'off'}:
            return False
    return default


def skill_level_index(level_key: str) -> int:
    try:
        return SKILL_LEVEL_ORDER.index(level_key)
    except ValueError:
        return -1


def max_branches_for_subclass(subclass: SkillSubclass) -> int:
    category = subclass.category
    if category and category.sort_order == 5 and subclass.sort_order == 1:
        return 2
    return 3


def is_skill_debug_enabled() -> bool:
    return os.environ.get(DEBUG_SKILLS_ENV, '').lower() in {'1', 'true', 'yes', 'on'}


def serialize_rule_card(card: RuleCard) -> dict[str, object]:
    return {
        'id': card.id,
        'category_id': card.category_id,
        'title': card.title,
        'short_desc': card.short_desc,
        'body': card.body,
        'style': card.style,
        'sort_order': card.sort_order,
        'created_at': card.created_at.isoformat() if card.created_at else None,
        'updated_at': card.updated_at.isoformat() if card.updated_at else None,
    }


def serialize_skill_requirement(requirement: SkillRequirement) -> dict[str, object]:
    return {
        'id': requirement.id,
        'req_type': requirement.req_type,
        'req_value': requirement.req_value,
    }


def serialize_skill_definition(skill: SkillDefinition) -> dict[str, object]:
    return {
        'id': skill.id,
        'branch_id': skill.branch_id,
        'level_key': skill.level_key,
        'name': skill.name,
        'cost_int': skill.cost_int,
        'ability_type': skill.ability_type,
        'distance_type': skill.distance_type,
        'distance_int': skill.distance_int,
        'components': skill.components,
        'cast_time_seconds': skill.cast_time_seconds,
        'duration_seconds': skill.duration_seconds,
        'description': skill.description,
        'is_enabled': bool(skill.is_enabled),
        'requirements': [serialize_skill_requirement(req) for req in skill.requirements],
    }


def build_skill_tree_payload() -> dict[str, object]:
    categories = SkillCategory.query.order_by(SkillCategory.sort_order.asc(), SkillCategory.id.asc()).all()
    subclasses_by_category = defaultdict(list)
    for row in SkillSubclass.query.order_by(SkillSubclass.sort_order, SkillSubclass.id):
        subclasses_by_category[row.category_id].append(row)
    branches_by_subclass = defaultdict(list)
    for row in SkillBranch.query.order_by(SkillBranch.sort_order, SkillBranch.branch_index, SkillBranch.id):
        branches_by_subclass[row.subclass_id].append(row)
    skills_by_branch = defaultdict(list)
    for row in SkillDefinition.query.options(selectinload(SkillDefinition.requirements)):
        skills_by_branch[row.branch_id].append(row)
    payload_categories: list[dict[str, object]] = []
    for category in categories:
        subclasses_payload: list[dict[str, object]] = []
        subclasses = subclasses_by_category[category.id]
        for subclass in subclasses:
            branches_payload: list[dict[str, object]] = []
            branches = branches_by_subclass[subclass.id]
            for branch in branches:
                skills = skills_by_branch[branch.id]
                skills_by_level = {skill.level_key: skill for skill in skills}
                ordered_nodes: list[dict[str, object]] = []
                for level_key in SKILL_LEVEL_ORDER:
                    skill = skills_by_level.get(level_key)
                    if skill:
                        ordered_nodes.append(serialize_skill_definition(skill))
                    else:
                        ordered_nodes.append({
                            'id': None,
                            'branch_id': branch.id,
                            'level_key': level_key,
                            'name': 'Порожньо',
                            'cost_int': None,
                            'ability_type': 'Passive',
                            'distance_type': 'SELF',
                            'distance_int': None,
                            'components': None,
                            'cast_time_seconds': None,
                            'duration_seconds': None,
                            'description': '',
                            'is_enabled': False,
                            'requirements': [],
                        })
                branches_payload.append({
                    'id': branch.id,
                    'subclass_id': branch.subclass_id,
                    'name': branch.name,
                    'sort_order': branch.sort_order,
                    'branch_index': branch.branch_index,
                    'skills': ordered_nodes,
                })
            subclasses_payload.append({
                'id': subclass.id,
                'category_id': subclass.category_id,
                'name': subclass.name,
                'sort_order': subclass.sort_order,
                'max_branches': max_branches_for_subclass(subclass),
                'branches': branches_payload,
            })
        payload_categories.append({
            'id': category.id,
            'name': category.name,
            'sort_order': category.sort_order,
            'subclasses': subclasses_payload,
        })
    return {'categories': payload_categories}


def ensure_profile_skill_state(profile_id: int) -> None:
    skill_ids = [row[0] for row in db.session.query(SkillDefinition.id).all()]
    if not skill_ids:
        return
    existing_skill_ids = {
        row[0]
        for row in db.session.query(ProfileSkillState.skill_id)
        .filter(ProfileSkillState.profile_id == profile_id)
        .all()
    }
    missing = [
        ProfileSkillState(profile_id=profile_id, skill_id=skill_id, is_active=False)
        for skill_id in skill_ids
        if skill_id not in existing_skill_ids
    ]
    if missing:
        db.session.bulk_save_objects(missing)
        db.session.commit()


def serialize_rule_category(category: RuleCategory) -> dict[str, object]:
    return {
        'id': category.id,
        'name': category.name,
        'sort_order': category.sort_order,
        'created_at': category.created_at.isoformat() if category.created_at else None,
        'updated_at': category.updated_at.isoformat() if category.updated_at else None,
    }


def get_or_create_item_type(
    name: str,
    *,
    stackable: bool = False,
    max_amount: int = DEFAULT_MAX_STACK,
    has_durability: bool = False,
    usable: bool = False,
    consumable: bool = False,
    equip_rules: Optional[str] = None,
    linked_weapon_type: Optional[str] = None,
) -> ItemType:
    item_type = ItemType.query.filter_by(name=name).first()
    if item_type:
        return item_type
    item_type = ItemType(
        name=name,
        stackable=stackable,
        max_amount=max_amount,
        has_durability=has_durability,
        usable=usable,
        consumable=consumable,
        equip_rules=equip_rules,
        linked_weapon_type=linked_weapon_type,
    )
    db.session.add(item_type)
    db.session.flush()
    return item_type


def normalize_rotation_value(rotated: Optional[int]) -> int:
    if rotated in {1, 90, True, '1', '90'}:
        return 1
    return 0


def has_durability(definition: ItemDefinition) -> bool:
    return definition.max_durability is not None


def parse_grade_value(raw_value) -> Optional[int]:
    if raw_value in (None, ''):
        return None
    try:
        parsed = int(raw_value)
    except (TypeError, ValueError):
        return None
    if parsed not in GRADE_LEVELS:
        return None
    return parsed


def grade_label(grade_value: Optional[int]) -> Optional[str]:
    if grade_value is None:
        return None
    return GRADE_LEVELS.get(grade_value)


def serialize_item_definition(definition: ItemDefinition) -> dict:
    return {
        'id': definition.id,
        'name': definition.name,
        'description': definition.description,
        'image': None,
        'show_icon': bool(definition.show_icon),
        'type': definition.item_type.name if definition.item_type else '',
        'quality': definition.quality,
        'grade': definition.grade,
        'grade_label': grade_label(definition.grade),
        'width': definition.w,
        'height': definition.h,
        'weight': definition.weight,
        'max_durability': definition.max_durability,
        'max_amount': normalized_max_amount(definition),
        'is_cloth': bool(definition.is_cloth),
        'bag_width': definition.bag_width,
        'bag_height': definition.bag_height,
        'fast_w': definition.fast_w,
        'fast_h': definition.fast_h,
        'ammo_type': definition.ammo_type,
        'armor_class': {
            'part': definition.armor_class_part,
            'min': definition.armor_class_min,
            'max': definition.armor_class_max,
            'ac': definition.armor_ac,
            'weight_class': definition.armor_weight_class or 'light',
            'coverage': definition_coverage(definition),
        },
    }


def log_debug(message: str, *args) -> None:
    if inventory_logger.handlers:
        inventory_logger.debug(message, *args)
    else:
        app.logger.debug(message, *args)


def giveid_debug_enabled() -> bool:
    config_value = app.config.get('DEBUG_GIVEID')
    if config_value is not None:
        return str(config_value).strip().lower() in {'1', 'true', 'yes', 'on'}
    return os.environ.get(DEBUG_GIVEID_ENV, '').strip().lower() in {'1', 'true', 'yes', 'on'}


def giveid_chat_debug_enabled() -> bool:
    config_value = app.config.get('DEBUG_GIVEID_CHAT')
    if config_value is not None:
        return str(config_value).strip().lower() in {'1', 'true', 'yes', 'on'}
    return os.environ.get(DEBUG_GIVEID_CHAT_ENV, '').strip().lower() in {'1', 'true', 'yes', 'on'}


def weapon_ammo_debug_enabled() -> bool:
    return os.environ.get(DEBUG_WEAPON_AMMO_ENV, '').strip().lower() in {'1', 'true', 'yes', 'on'}


def log_weapon_ammo_step(
    lobby_id: Optional[int],
    user_id: Optional[int],
    message: str,
    *args,
) -> None:
    if not weapon_ammo_debug_enabled():
        return
    formatted = message % args if args else message
    log_debug('[WeaponAmmo] %s', formatted)
    if lobby_id and user_id:
        chat_session = db.create_scoped_session()
        try:
            chat_session.add(ChatMessage(
                lobby_id=lobby_id,
                user_id=user_id,
                message=f'[WeaponAmmo] {formatted}',
                is_system=True,
            ))
            chat_session.commit()
        except SQLAlchemyError:
            chat_session.rollback()
        finally:
            chat_session.remove()


def send_system_chat(lobby_id: Optional[int], message: str, *, user_id: Optional[int] = None) -> None:
    if not lobby_id:
        return
    resolved_user_id = user_id or master_user_id(lobby_id)
    if not resolved_user_id:
        return
    chat_session = db.create_scoped_session()
    try:
        chat_session.add(ChatMessage(
            lobby_id=lobby_id,
            user_id=resolved_user_id,
            message=message,
            is_system=True,
        ))
        chat_session.commit()
    except SQLAlchemyError:
        chat_session.rollback()
    finally:
        chat_session.remove()


def giveid_chat_log(lobby_id: Optional[int], message: str, *, user_id: Optional[int] = None) -> None:
    if not lobby_id:
        return
    resolved_user_id = user_id or master_user_id(lobby_id)
    if not resolved_user_id:
        return
    chat_session = db.create_scoped_session()
    try:
        chat_session.add(ChatMessage(
            lobby_id=lobby_id,
            user_id=resolved_user_id,
            message=message,
            is_system=True,
        ))
        chat_session.commit()
    except SQLAlchemyError:
        chat_session.rollback()
    finally:
        chat_session.remove()


def log_giveid_step(
    lobby_id: Optional[int],
    user_id: Optional[int],
    request_id: Optional[str],
    message: str,
    *,
    level: str = 'info',
    force: bool = False,
) -> None:
    if not lobby_id:
        return
    if not giveid_chat_debug_enabled() and not force:
        return
    formatted_message = f'[GiveID][{request_id}] {message}' if request_id else f'[GiveID] {message}'
    giveid_chat_log(lobby_id, formatted_message, user_id=user_id)


def log_shop_debug(message: str, *args) -> None:
    if os.environ.get(SHOP_DEBUG_ENV, '').strip() in {'1', 'true', 'yes'}:
        log_debug(message, *args)


def serialize_chat_message(message: ChatMessage) -> dict:
    return {
        'id': message.id,
        'user_id': message.user_id,
        'sender': message.user.nickname if message.user else '',
        'message': message.message,
        'is_system': bool(message.is_system),
        'created_at': message.created_at.isoformat() if message.created_at else None,
    }


def create_chat_message(lobby_id: int, user_id: int, message: str, *, is_system: bool = False) -> ChatMessage:
    chat_message = ChatMessage(
        lobby_id=lobby_id,
        user_id=user_id,
        message=message,
        is_system=is_system,
    )
    db.session.add(chat_message)
    return chat_message


def skill_check_required_successes(difficulty: int) -> int:
    normalized = max(5, min(30, difficulty))
    return max(1, min(6, math.ceil(normalized / 5)))


def skill_check_max_failures(difficulty: int) -> int:
    normalized = max(5, min(30, difficulty))
    if normalized >= 25:
        return 2
    if normalized >= 15:
        return 3
    return 4


def serialize_skill_check(check: ActiveSkillCheck) -> dict:
    return {
        'id': check.id,
        'lobby_id': check.lobby_id,
        'target_user_id': check.target_user_id,
        'difficulty': check.difficulty,
        'required_successes': check.required_successes,
        'max_failures': check.max_failures,
        'successes': check.successes,
        'failures': check.failures,
        'status': check.status,
        'created_at': check.created_at.isoformat(),
        'pending_until': check.pending_until.isoformat() if check.pending_until else None,
        'started_at': check.started_at.isoformat() if check.started_at else None,
        'expires_at': check.expires_at.isoformat() if check.expires_at else None,
        'result': check.result,
    }


def skill_check_expired(check: ActiveSkillCheck) -> bool:
    now = datetime.utcnow()
    if check.status == 'pending' and check.pending_until and now >= check.pending_until:
        return True
    if check.status == 'active' and check.expires_at and now >= check.expires_at:
        return True
    return False


def complete_skill_check(check: ActiveSkillCheck, *, success: bool, reason: Optional[str] = None) -> None:
    if check.status == 'completed':
        return
    check.status = 'completed'
    check.result = 'success' if success else 'failure'
    ACTIVE_SKILL_CHECKS.pop(check.lobby_id, None)

    target = User.query.get(check.target_user_id)
    if not target:
        return

    if success:
        message = (
            f'✅ Skill Check: {target.nickname} успішно пройшов перевірку '
            f'({check.successes}/{check.required_successes}).'
        )
    else:
        suffix = f' Причина: {reason}.' if reason else ''
        message = (
            f'❌ Skill Check: {target.nickname} провалив перевірку '
            f'({check.failures}/{check.max_failures}).{suffix}'
        )

    create_chat_message(check.lobby_id, target.id, message, is_system=True)
    db.session.commit()


def is_lobby_master(user: User, lobby_id: int) -> bool:
    lobby = Lobby.query.get(lobby_id)
    if not lobby:
        return False
    if lobby.admin_id == user.id:
        return True
    membership = LobbyMember.query.filter_by(lobby_id=lobby_id, user_id=user.id).first()
    return bool(membership and membership.role == 'master')


def item_display_name(instance: ItemInstance) -> str:
    return instance.custom_name or instance.definition.name


def normalize_ammo_type(value: Optional[str]) -> str:
    return (value or '').strip().lower()


def stackable_type(definition: ItemDefinition) -> bool:
    if has_durability(definition):
        return False
    max_amount = definition.max_stack
    if max_amount is not None:
        return max_amount > 1
    return bool(definition.item_type and definition.item_type.stackable)


def normalized_max_amount(definition: ItemDefinition) -> int:
    if has_durability(definition):
        return 1
    max_amount = definition.max_stack
    if max_amount is None:
        if not definition.item_type or not definition.item_type.stackable:
            return 1
        max_amount = definition.item_type.max_amount or DEFAULT_MAX_STACK
    return max(max_amount, 1)


def normalize_stack_amount(definition: ItemDefinition, amount: int) -> int:
    if not stackable_type(definition):
        return 1
    return min(max(amount, 1), normalized_max_amount(definition))


def split_stack_amounts(definition: ItemDefinition, amount: int) -> list[int]:
    total = max(amount, 1)
    if not stackable_type(definition):
        return [1 for _ in range(total)]
    max_amount = normalized_max_amount(definition)
    stacks = []
    remaining = total
    while remaining > max_amount:
        stacks.append(max_amount)
        remaining -= max_amount
    stacks.append(remaining)
    return stacks


def initial_str_current(definition: ItemDefinition) -> int:
    if has_durability(definition):
        return max(definition.max_durability or 1, 1)
    return 0


def compute_inventory_weight(
    instances: list[ItemInstance],
    *,
    user_id: Optional[int] = None,
    log_context: str = 'inventory',
) -> float:
    weight_logged = False
    weights = []
    inventory_debug = os.environ.get(INVENTORY_DEBUG_ENV, '').strip() in {'1', 'true', 'yes'}
    for instance in instances:
        definition = instance.definition
        effective_amount = max(instance.amount or 0, 0)
        if definition.weight is None and not weight_logged:
            log_weight_breakdown(instances, 'missing_weight')
            weight_logged = True
        item_weight = (definition.weight or 0) * effective_amount
        weights.append(item_weight)
        if inventory_debug:
            inventory_logger.debug(
                'Inventory weight item id=%s template=%s weight=%s amount=%s contribution=%.2f',
                instance.id,
                definition.id,
                definition.weight,
                effective_amount,
                item_weight,
            )
    total_weight = sum(weights)
    if inventory_debug:
        inventory_logger.debug(
            'Inventory weight total (%s) user=%s current=%.2f',
            log_context,
            user_id,
            total_weight,
        )
    return total_weight


def compute_weight_capacity(attributes: CharacterAttributes) -> int:
    strength_value = max(attributes.strength or 0, 0)
    formula = resolve_attribute_formula()
    strength_modifier = compute_attribute_modifier_safe(strength_value, formula)
    return max(3, (strength_modifier + 2) * 5)


def compute_max_carry_weight(attributes: CharacterAttributes, *, capacity=None):
    comfort = compute_weight_capacity(attributes) if capacity is None else capacity
    return comfort * 3 + race_bonuses(attributes.race)['capacity']


def build_weight_payload(user_id: int, *, log_context: str = 'inventory') -> dict:
    instances = ItemInstance.query.filter_by(owner_id=user_id).all()
    current_weight = compute_inventory_weight(instances, user_id=user_id, log_context=log_context)
    attributes = ensure_character_attributes(user_id)
    capacity = compute_weight_capacity(attributes)
    log_debug(
        'Inventory weight (%s) user=%s instances=%s current=%.2f capacity=%s',
        log_context,
        user_id,
        len(instances),
        current_weight,
        capacity,
    )
    return {'current': round(current_weight, 2), 'capacity': capacity,
            'maximum': compute_max_carry_weight(attributes, capacity=capacity)}


def compute_max_stats(strength: int) -> tuple[int, int]:
    base_strength = strength or 10
    hp_max = max(1, 10 + base_strength * 2)
    mana_max = max(1, 5 + base_strength)
    return hp_max, mana_max


def recompute_stats_max(stats: CharacterStats) -> bool:
    hp_max, mana_max = compute_max_stats(stats.strength)
    updated = False
    if stats.hp_max != hp_max:
        stats.hp_max = hp_max
        updated = True
    if stats.mana_max != mana_max:
        stats.mana_max = mana_max
        updated = True
    stats.hp_current = min(stats.hp_current or hp_max, hp_max)
    stats.mana_current = min(stats.mana_current or mana_max, mana_max)
    return updated


def ensure_character_stats(user_id: int) -> CharacterStats:
    stats = CharacterStats.query.filter_by(user_id=user_id).first()
    if not stats:
        stats = CharacterStats(user_id=user_id, strength=10)
        db.session.add(stats)
    hp_max, mana_max = compute_max_stats(stats.strength or 10)
    if stats.hp_max is None:
        stats.hp_max = hp_max
    if stats.mana_max is None:
        stats.mana_max = mana_max
    if stats.hp_current is None:
        stats.hp_current = stats.hp_max
    if stats.mana_current is None:
        stats.mana_current = stats.mana_max
    if stats.armor_class is None:
        stats.armor_class = 10
    if stats.hungry is None:
        stats.hungry = 100
    if stats.hp_head is None:
        stats.hp_head = 0
    if stats.hp_torso is None:
        stats.hp_torso = 0
    if stats.hp_belly is None:
        stats.hp_belly = 0
    if stats.hp_left_arm is None:
        stats.hp_left_arm = 0
    if stats.hp_right_arm is None:
        stats.hp_right_arm = 0
    if stats.hp_left_leg is None:
        stats.hp_left_leg = 0
    if stats.hp_right_leg is None:
        stats.hp_right_leg = 0
    if stats.blood is None:
        stats.blood = 0
    if stats.reason is None:
        stats.reason = 0
    stats.hp_current = min(stats.hp_current or 0, stats.hp_max or hp_max)
    stats.mana_current = min(stats.mana_current or 0, stats.mana_max or mana_max)
    stats.hungry = min(max(stats.hungry or 0, 0), 100)
    db.session.commit()
    return stats


ATTRIBUTE_COLUMN_MAP = {
    'str': 'strength',
    'dex': 'dexterity',
    'con': 'constitution',
    'int': 'intelligence',
    'wis': 'wisdom',
    'cha': 'charisma',
}


def mastery_from_attributes(attributes: CharacterAttributes) -> int:
    """Use only the six stored base attributes, never modifiers or equipment."""
    total = sum(getattr(attributes, column) or 0 for column in ATTRIBUTE_COLUMN_MAP.values())
    return 1 + sum(total >= threshold for threshold in (54, 150, 294, 486))


def ensure_character_attributes(user_id: int) -> CharacterAttributes:
    attributes = CharacterAttributes.query.filter_by(user_id=user_id).first()
    if not attributes:
        attributes = CharacterAttributes(user_id=user_id)
        db.session.add(attributes)
    if attributes.race is None:
        attributes.race = ''
    for key, column in ATTRIBUTE_COLUMN_MAP.items():
        if getattr(attributes, column) is None:
            setattr(attributes, column, 4)
    attributes.mastery = mastery_from_attributes(attributes)
    db.session.commit()
    return attributes


@dataclass(frozen=True)
class StatFormulaContext:
    stats: CharacterStats
    attributes: CharacterAttributes
    equipment: dict[str, float]


STAT_FORMULA_VARIABLE_REGISTRY = {
    'STR': lambda ctx: ctx.attributes.strength,
    'DEX': lambda ctx: ctx.attributes.dexterity,
    'CON': lambda ctx: ctx.attributes.constitution,
    'INT': lambda ctx: ctx.attributes.intelligence,
    'WIS': lambda ctx: ctx.attributes.wisdom,
    'CHA': lambda ctx: ctx.attributes.charisma,
    'str': lambda ctx: ctx.attributes.strength,
    'dex': lambda ctx: ctx.attributes.dexterity,
    'con': lambda ctx: ctx.attributes.constitution,
    'int': lambda ctx: ctx.attributes.intelligence,
    'wis': lambda ctx: ctx.attributes.wisdom,
    'cha': lambda ctx: ctx.attributes.charisma,
    'HP': lambda ctx: ctx.stats.hp_current,
    'MaxHP': lambda ctx: ctx.stats.hp_max,
    'Mana': lambda ctx: ctx.stats.mana_current,
    'MaxMana': lambda ctx: ctx.stats.mana_max,
    'ArmorClass': lambda ctx: ctx.stats.armor_class,
    'Hungry': lambda ctx: ctx.stats.hungry,
    'hp_current': lambda ctx: ctx.stats.hp_current,
    'hp_max': lambda ctx: ctx.stats.hp_max,
    'mana_current': lambda ctx: ctx.stats.mana_current,
    'mana_max': lambda ctx: ctx.stats.mana_max,
    'armor_class': lambda ctx: ctx.stats.armor_class,
    'hungry': lambda ctx: ctx.stats.hungry,
    'ArmorBaseDef': lambda ctx: ctx.equipment.get('ArmorBaseDef', 0),
    'ArmorHead': lambda ctx: ctx.equipment.get('ArmorHead', 0),
    'ArmorTorso': lambda ctx: ctx.equipment.get('ArmorTorso', 0),
    'ArmorBelly': lambda ctx: ctx.equipment.get('ArmorBelly', 0),
    'ArmorLeftArm': lambda ctx: ctx.equipment.get('ArmorLeftArm', 0),
    'ArmorRightArm': lambda ctx: ctx.equipment.get('ArmorRightArm', 0),
    'ArmorLeftLeg': lambda ctx: ctx.equipment.get('ArmorLeftLeg', 0),
    'ArmorRightLeg': lambda ctx: ctx.equipment.get('ArmorRightLeg', 0),
    'HPHead': lambda ctx: ctx.stats.hp_head,
    'HPTorso': lambda ctx: ctx.stats.hp_torso,
    'HPBelly': lambda ctx: ctx.stats.hp_belly,
    'HPLeftArm': lambda ctx: ctx.stats.hp_left_arm,
    'HPRightArm': lambda ctx: ctx.stats.hp_right_arm,
    'HPLeftLeg': lambda ctx: ctx.stats.hp_left_leg,
    'HPRightLeg': lambda ctx: ctx.stats.hp_right_leg,
    'Reason': lambda ctx: ctx.stats.reason,
    'armor_head': lambda ctx: ctx.equipment.get('ArmorHead', 0),
    'armor_torso': lambda ctx: ctx.equipment.get('ArmorTorso', 0),
    'armor_belly': lambda ctx: ctx.equipment.get('ArmorBelly', 0),
    'armor_left_arm': lambda ctx: ctx.equipment.get('ArmorLeftArm', 0),
    'armor_right_arm': lambda ctx: ctx.equipment.get('ArmorRightArm', 0),
    'armor_left_leg': lambda ctx: ctx.equipment.get('ArmorLeftLeg', 0),
    'armor_right_leg': lambda ctx: ctx.equipment.get('ArmorRightLeg', 0),
    'hp_head': lambda ctx: ctx.stats.hp_head,
    'hp_torso': lambda ctx: ctx.stats.hp_torso,
    'hp_belly': lambda ctx: ctx.stats.hp_belly,
    'hp_left_arm': lambda ctx: ctx.stats.hp_left_arm,
    'hp_right_arm': lambda ctx: ctx.stats.hp_right_arm,
    'hp_left_leg': lambda ctx: ctx.stats.hp_left_leg,
    'hp_right_leg': lambda ctx: ctx.stats.hp_right_leg,
    'reason': lambda ctx: ctx.stats.reason,
}


def _build_equipment_variables(character_id: int) -> dict[str, float]:
    equipped_containers = list(EQUIPMENT_GRIDS.keys()) + list(SPECIAL_GRIDS.keys())
    equipped_instances = ItemInstance.query.filter(
        ItemInstance.owner_id == character_id,
        ItemInstance.container_i.in_(equipped_containers),
    ).all()
    armor_containers = {
        'equip_armor',
        'equip_shield',
        'equip_head',
        'equip_shirt',
        'equip_pants',
        'equip_boots',
    }

    def armor_value(instance: ItemInstance) -> float:
        definition = instance.definition
        if not definition:
            return 0
        if definition.armor_class_max is not None:
            return float(max(definition.armor_class_max, 0))
        if definition.armor_class_min is not None:
            return float(max(definition.armor_class_min, 0))
        return 0

    armor_base_def = sum(
        (instance.definition.max_durability or 0)
        for instance in equipped_instances
        if instance.definition and instance.container_i in armor_containers
    )

    armor_head = 0.0
    armor_torso = 0.0
    armor_belly = 0.0
    armor_left_arm = 0.0
    armor_right_arm = 0.0
    armor_left_leg = 0.0
    armor_right_leg = 0.0

    for instance in equipped_instances:
        definition = instance.definition
        if not definition:
            continue
        part = (definition.armor_class_part or '').strip().lower()
        value = armor_value(instance)
        if value <= 0:
            continue
        if part == 'head':
            armor_head += value
        elif part == 'shirt':
            armor_torso += value
        elif part == 'armor':
            armor_belly += value
        elif part in {'pants', 'boots'}:
            armor_left_leg += value
            armor_right_leg += value

    return {
        'ArmorBaseDef': armor_base_def,
        'ArmorHead': armor_head,
        'ArmorTorso': armor_torso,
        'ArmorBelly': armor_belly,
        'ArmorLeftArm': armor_left_arm,
        'ArmorRightArm': armor_right_arm,
        'ArmorLeftLeg': armor_left_leg,
        'ArmorRightLeg': armor_right_leg,
    }


def build_stat_formula_context_from(
    stats: CharacterStats,
    attributes: CharacterAttributes,
    equipment: dict[str, float],
) -> dict[str, float]:
    context = StatFormulaContext(stats=stats, attributes=attributes, equipment=equipment)
    resolved = {}
    for name, resolver in STAT_FORMULA_VARIABLE_REGISTRY.items():
        value = resolver(context)
        resolved[name] = float(value or 0)
    return resolved


def build_stat_formula_context(character_id: int) -> dict[str, float]:
    stats = ensure_character_stats(character_id)
    attributes = ensure_character_attributes(character_id)
    equipment = _build_equipment_variables(character_id)
    return build_stat_formula_context_from(stats, attributes, equipment)


class StatFormulaError(ValueError):
    pass


MAX_POW_ABS_INPUT = 1_000_000.0
MAX_POW_ABS_RESULT = 1_000_000_000.0


def validate_stat_formula(expression: str, allowed_names: set[str]) -> ast.Expression:
    try:
        tree = ast.parse(expression, mode='eval')
    except SyntaxError as exc:
        raise StatFormulaError('Invalid syntax.') from exc

    def validate_node(node: ast.AST) -> None:
        if isinstance(node, ast.Expression):
            validate_node(node.body)
            return
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise StatFormulaError('Only numeric literals are allowed.')
            return
        if isinstance(node, ast.Name):
            if node.id not in allowed_names:
                raise StatFormulaError(f'Unknown identifier: {node.id}')
            return
        if isinstance(node, ast.BinOp):
            if not isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
                raise StatFormulaError('Only +, -, *, / operators are allowed.')
            validate_node(node.left)
            validate_node(node.right)
            return
        if isinstance(node, ast.UnaryOp):
            if not isinstance(node.op, (ast.UAdd, ast.USub)):
                raise StatFormulaError('Only unary + and - are allowed.')
            validate_node(node.operand)
            return
        if isinstance(node, ast.Call):
            if node.keywords:
                raise StatFormulaError('Only positional arguments are allowed.')
            if not isinstance(node.func, ast.Name):
                raise StatFormulaError('Only simple function names are allowed.')
            func_name = node.func.id
            if func_name not in {'round', 'floor', 'ceil', 'min', 'max', 'clamp', 'sqrt', 'pow'}:
                raise StatFormulaError(f'Unsupported function: {func_name}')
            arg_count = len(node.args)
            if func_name == 'round' and arg_count not in {1, 2}:
                raise StatFormulaError('round() expects 1 or 2 arguments.')
            if func_name in {'floor', 'ceil'} and arg_count != 1:
                raise StatFormulaError(f'{func_name}() expects 1 argument.')
            if func_name == 'sqrt' and arg_count != 1:
                raise StatFormulaError('sqrt() expects 1 argument.')
            if func_name in {'min', 'max'} and arg_count < 1:
                raise StatFormulaError(f'{func_name}() expects at least 1 argument.')
            if func_name == 'clamp' and arg_count != 3:
                raise StatFormulaError('clamp() expects 3 arguments.')
            if func_name == 'pow' and arg_count != 2:
                raise StatFormulaError('pow() expects 2 arguments.')
            for arg in node.args:
                validate_node(arg)
            return
        raise StatFormulaError(f'Disallowed syntax: {node.__class__.__name__}')

    validate_node(tree)
    return tree


def evaluate_stat_formula(expression: str, context: dict[str, float]) -> float:
    allowed_names = set(context.keys())
    tree = validate_stat_formula(expression, allowed_names)

    def eval_node(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return eval_node(node.body)
        if isinstance(node, ast.Constant):
            return float(node.value)
        if isinstance(node, ast.Name):
            return float(context[node.id])
        if isinstance(node, ast.UnaryOp):
            operand = eval_node(node.operand)
            return operand if isinstance(node.op, ast.UAdd) else -operand
        if isinstance(node, ast.BinOp):
            left = eval_node(node.left)
            right = eval_node(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                if right == 0:
                    raise StatFormulaError('Division by zero.')
                return left / right
        if isinstance(node, ast.Call):
            func_name = node.func.id
            args = [eval_node(arg) for arg in node.args]
            if any(not isinstance(arg, (int, float)) for arg in args):
                raise StatFormulaError('Only numeric arguments are allowed.')
            if func_name == 'round':
                if len(args) == 1:
                    return float(round(args[0]))
                if len(args) == 2:
                    digits = args[1]
                    if not float(digits).is_integer():
                        raise StatFormulaError('round() expects an integer number of digits.')
                    return float(round(args[0], int(digits)))
            if func_name == 'floor':
                return float(math.floor(args[0]))
            if func_name == 'ceil':
                return float(math.ceil(args[0]))
            if func_name == 'sqrt':
                value = float(args[0])
                if value < 0:
                    raise StatFormulaError('sqrt() expects a non-negative value.')
                return float(math.sqrt(value))
            if func_name == 'min':
                return float(min(args))
            if func_name == 'max':
                return float(max(args))
            if func_name == 'clamp':
                value, lo, hi = args
                return float(min(max(value, lo), hi))
            if func_name == 'pow':
                base, exponent = (max(min(float(arg), MAX_POW_ABS_INPUT), -MAX_POW_ABS_INPUT) for arg in args)
                try:
                    result = math.pow(base, exponent)
                except (OverflowError, ValueError) as exc:
                    raise StatFormulaError('pow() failed to compute.') from exc
                if not math.isfinite(result):
                    raise StatFormulaError('pow() produced non-finite value.')
                if abs(result) > MAX_POW_ABS_RESULT:
                    return math.copysign(MAX_POW_ABS_RESULT, result)
                return float(result)
        raise StatFormulaError('Disallowed expression.')

    return eval_node(tree)


class RollValidationError(ValueError):
    pass


ROLL_COMMAND_PATTERN = re.compile(
    r'^(?P<count>\d+|\{[^{}]+\})d(?P<faces>\d+)(?P<modifier>\s*[+-]\s*(?:\d+|\{[^{}]+\}))?\s*$'
)
ROLL_MODIFIER_PATTERN = re.compile(r'^(?P<sign>[+-])\s*(?P<value>\d+|\{[^{}]+\})$')


def build_roll_context(user_id: int) -> dict[str, float]:
    stats = ensure_character_stats(user_id)
    attributes = ensure_character_attributes(user_id)
    equipment = _build_equipment_variables(user_id)
    context = build_stat_formula_context_from(stats, attributes, equipment)
    context['MANA'] = float(stats.mana_current or 0)
    return context


def _resolve_roll_value(value_text: str, context: dict[str, float]) -> int:
    if value_text.startswith('{') and value_text.endswith('}'):
        expression = value_text[1:-1].strip()
        if not expression:
            raise RollValidationError('Empty formula.')
        try:
            value = evaluate_stat_formula(expression, context)
        except StatFormulaError as exc:
            app.logger.warning('Roll formula error formula="%s" error="%s"', expression, exc)
            raise
    else:
        if not value_text.isdigit():
            raise RollValidationError('Invalid literal.')
        value = float(int(value_text))
    if not math.isfinite(value) or not float(value).is_integer():
        raise RollValidationError('Non-integer value.')
    return int(value)


def parse_roll_text(roll_text: str, context: dict[str, float]) -> dict[str, object]:
    match = ROLL_COMMAND_PATTERN.match(roll_text)
    if not match:
        raise RollValidationError('Invalid syntax.')
    count_text = match.group('count')
    faces_text = match.group('faces')
    modifier_text = match.group('modifier')
    count = _resolve_roll_value(count_text, context)
    faces = int(faces_text)
    if count <= 0 or count > 100:
        raise RollValidationError('Invalid dice count.')
    if faces <= 0 or faces > 100:
        raise RollValidationError('Invalid dice faces.')

    modifier_value = None
    modifier_literal = None
    modifier_sign = None
    if modifier_text:
        modifier_match = ROLL_MODIFIER_PATTERN.match(modifier_text.strip())
        if not modifier_match:
            raise RollValidationError('Invalid modifier.')
        modifier_sign = modifier_match.group('sign')
        modifier_raw = modifier_match.group('value')
        modifier_literal = f"{modifier_sign}{modifier_raw}"
        modifier_value = _resolve_roll_value(modifier_raw, context)
    return {
        'count': count,
        'faces': faces,
        'modifier_sign': modifier_sign,
        'modifier_value': modifier_value,
        'modifier_literal': modifier_literal,
    }


def format_roll_results(rolls: list[int], faces: int) -> str:
    if not rolls:
        return '()'
    parts = []
    for value in rolls:
        classes = ['roll-result']
        if value == 1:
            classes.append('roll-result--min')
        elif value == faces:
            classes.append('roll-result--max')
        class_attr = ' '.join(classes)
        parts.append(f'<span class="{class_attr}">{value}</span>')
    return f"({', '.join(parts)})"


def build_roll_message(
    *,
    username: str,
    roll_text: str,
    rolls: list[int],
    faces: int,
    modifier_literal: Optional[str],
    modifier_sign: Optional[str],
    modifier_value: Optional[int],
) -> str:
    safe_username = html.escape(username)
    safe_roll_text = html.escape(roll_text)
    line_one = f'{safe_username} – {safe_roll_text}'

    line_two = format_roll_results(rolls, faces)
    if modifier_literal:
        line_two = f'{line_two} {html.escape(modifier_literal)}'

    total = sum(rolls)
    if modifier_sign and modifier_value is not None:
        signed_modifier = modifier_value if modifier_sign == '+' else -modifier_value
        modifier_display_sign = '+' if signed_modifier >= 0 else '-'
        modifier_display_value = abs(signed_modifier)
        final_total = total + signed_modifier
        line_three = f'SUM: {total} {modifier_display_sign} {modifier_display_value} = {final_total}'
    else:
        line_three = f'SUM: {total}'
    return f'{line_one}<br>{line_two}<br>{line_three}'


def create_roll_chat_message(
    lobby_id: int,
    actor: User,
    roll_text: str,
    *,
    target_user_id: Optional[int] = None,
) -> ChatMessage:
    context = build_roll_context(target_user_id or actor.id)
    try:
        parsed = parse_roll_text(roll_text, context)
    except (RollValidationError, StatFormulaError, TypeError, ValueError):
        return create_chat_message(lobby_id, actor.id, ROLL_INVALID_MESSAGE, is_system=True)
    rolls = [random.randint(1, parsed['faces']) for _ in range(parsed['count'])]
    message_html = build_roll_message(
        username=actor.nickname or 'User',
        roll_text=roll_text,
        rolls=rolls,
        faces=parsed['faces'],
        modifier_literal=parsed['modifier_literal'],
        modifier_sign=parsed['modifier_sign'],
        modifier_value=parsed['modifier_value'],
    )
    return create_chat_message(lobby_id, actor.id, message_html, is_system=True)


def get_character_formulas(lobby_id: int, user_id: int) -> dict[str, str]:
    records = CharacterFormula.query.filter_by(lobby_id=lobby_id, user_id=user_id).all()
    return {record.field_key: record.formula for record in records}


def upsert_character_formula(lobby_id: int, user_id: int, field_key: str, formula: str) -> None:
    record = CharacterFormula.query.filter_by(
        lobby_id=lobby_id,
        user_id=user_id,
        field_key=field_key,
    ).first()
    if record:
        record.formula = formula
    else:
        record = CharacterFormula(
            lobby_id=lobby_id,
            user_id=user_id,
            field_key=field_key,
            formula=formula,
        )
        db.session.add(record)


def delete_character_formula(lobby_id: int, user_id: int, field_key: str) -> None:
    record = CharacterFormula.query.filter_by(
        lobby_id=lobby_id,
        user_id=user_id,
        field_key=field_key,
    ).first()
    if record:
        db.session.delete(record)


def recompute_character_formulas(
    lobby_id: int,
    user_id: int,
    *,
    stat_keys: Optional[list[str]] = None,
    actor_id: Optional[int] = None,
) -> tuple[dict[str, dict[str, float]], dict[str, dict[str, str]]]:
    formulas = get_character_formulas(lobby_id, user_id)
    if not formulas:
        return {}, {}
    if stat_keys:
        target_keys = [key for key in CHARACTER_FORMULA_ORDER if key in stat_keys and key in formulas]
    else:
        target_keys = [key for key in CHARACTER_FORMULA_ORDER if key in formulas]
    stats = ensure_character_stats(user_id)
    attributes = ensure_character_attributes(user_id)
    equipment = _build_equipment_variables(user_id)
    context = build_stat_formula_context_from(stats, attributes, equipment)
    results = {}
    errors = {}
    for stat_key in target_keys:
        formula = (formulas.get(stat_key) or '').strip()
        if not formula:
            continue
        try:
            value = evaluate_stat_formula(formula, context)
        except StatFormulaError as exc:
            error_message = str(exc)
            errors[stat_key] = {'error': error_message}
            log_message = (
                'Formula error '
                f'lobby_id={lobby_id} '
                f'character_id={user_id} '
                f'stat_name={stat_key} '
                f'formula="{formula}" '
                f'error="{error_message}"'
            )
            app.logger.warning(log_message)
            send_system_chat(lobby_id, log_message, user_id=actor_id)
            continue
        field_name = CHARACTER_FORMULA_FIELD_MAP.get(stat_key)
        if not field_name:
            continue
        setattr(stats, field_name, value)
        if field_name == 'hp_max':
            stats.hp_current = min(stats.hp_current or 0, value)
        if field_name == 'mana_max':
            stats.mana_current = min(stats.mana_current or 0, value)
        results[stat_key] = {'value': value}
        context = build_stat_formula_context_from(stats, attributes, equipment)
    if results:
        db.session.commit()
    return results, errors


class FormulaError(ValueError):
    pass


def _safe_eval_expression(expression: str, *, stat_value: int) -> float:
    try:
        tree = ast.parse(expression, mode='eval')
    except SyntaxError as exc:
        raise FormulaError('invalid_syntax') from exc

    def eval_node(node):
        if isinstance(node, ast.Expression):
            return eval_node(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)):
                return node.value
            raise FormulaError('invalid_constant')
        if isinstance(node, ast.Name):
            if node.id == 'stat':
                return stat_value
            raise FormulaError('invalid_name')
        if isinstance(node, ast.BinOp):
            left = eval_node(node.left)
            right = eval_node(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right
            if isinstance(node.op, ast.FloorDiv):
                return left // right
            if isinstance(node.op, ast.Mod):
                return left % right
            raise FormulaError('invalid_operator')
        if isinstance(node, ast.UnaryOp):
            operand = eval_node(node.operand)
            if isinstance(node.op, ast.UAdd):
                return +operand
            if isinstance(node.op, ast.USub):
                return -operand
            raise FormulaError('invalid_unary')
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise FormulaError('invalid_call')
            func_name = node.func.id
            if func_name not in {'min', 'max', 'floor', 'sqrt'}:
                raise FormulaError('invalid_call')
            args = [eval_node(arg) for arg in node.args]
            if func_name in {'min', 'max'}:
                if not args:
                    raise FormulaError('invalid_call')
                return min(args) if func_name == 'min' else max(args)
            if len(args) != 1:
                raise FormulaError('invalid_call')
            if func_name == 'floor':
                return math.floor(args[0])
            if args[0] < 0:
                raise FormulaError('invalid_call')
            return math.sqrt(args[0])
        raise FormulaError('invalid_expression')

    return eval_node(tree)


def compute_attribute_modifier(stat_value: int, formula: str) -> int:
    value = _safe_eval_expression(formula, stat_value=stat_value)
    if isinstance(value, float):
        return math.floor(value)
    return int(value)


def resolve_attribute_formula() -> str:
    formula_record = ensure_attribute_formula()
    return formula_record.formula or DEFAULT_ATTRIBUTE_FORMULA


def compute_attribute_modifier_safe(stat_value: int, formula: str) -> int:
    try:
        return compute_attribute_modifier(stat_value, formula)
    except FormulaError:
        return compute_attribute_modifier(stat_value, DEFAULT_ATTRIBUTE_FORMULA)


def compute_attribute_modifiers(attributes: CharacterAttributes, formula: str) -> dict[str, int]:
    return {
        key: compute_attribute_modifier_safe(getattr(attributes, column) or 0, formula)
        for key, column in ATTRIBUTE_COLUMN_MAP.items()
    }


def compute_character_derived_stats(
    user: User,
    stats: CharacterStats,
    attributes: CharacterAttributes,
) -> dict[str, object]:
    formula = resolve_attribute_formula()
    modifiers = compute_attribute_modifiers(attributes, formula)
    class_mod = CLASS_MOD_KI.get(user.character_class or '???', 0)
    mastery = mastery_from_attributes(attributes)
    ki_base = (mastery + math.sqrt(max(attributes.wisdom or 0, 0))) * class_mod
    ki_max = max(0, math.floor(ki_base))
    ki_current = stats.ki_current if stats.ki_current is not None else min(ki_max, 100)
    ki_current = max(ki_current, 0)
    dex_modifier = modifiers.get('dex', 0)
    speed = 0 if dex_modifier <= -3 else race_bonuses(attributes.race)['speed'] + 1.5 * dex_modifier
    return {
        'ki_max': ki_max,
        'ki_current': ki_current,
        'speed': speed,
        'modifiers': modifiers,
        'formula': formula,
    }


def build_attributes_payload(user_id: int, viewer: Optional[User], lobby_id: Optional[int]) -> dict:
    attributes = ensure_character_attributes(user_id)
    formula = resolve_attribute_formula()
    modifiers = compute_attribute_modifiers(attributes, formula)
    return {
        'race': normalize_race(attributes.race),
        'race_label': race_bonuses(attributes.race)['name'] if normalize_race(attributes.race) else '',
        'mastery': mastery_from_attributes(attributes),
        'debuffs': attributes.debuffs or '',
        'diseases': attributes.diseases or '',
        'stats': {
            'str': attributes.strength,
            'dex': attributes.dexterity,
            'con': attributes.constitution,
            'int': attributes.intelligence,
            'wis': attributes.wisdom,
            'cha': attributes.charisma,
        },
        'modifiers': modifiers,
        'formula': formula if viewer and is_master(viewer, lobby_id) else None,
    }


def cleanup_starter_kit() -> None:
    starter_names = {
        'Меч найманця',
        'Шкіряна броня',
        'Баклер',
        'Дорожній рюкзак',
        'Шолом розвідника',
        'Подорожня сорочка',
        'Штани шукача',
        'Черевики мандрівника',
        'Амулет вітру',
        'Зілля лікування',
        'Стрілковий набір',
        'Мішечок монет',
    }
    starter_defs = ItemDefinition.query.filter(ItemDefinition.name.in_(starter_names)).all()
    if not starter_defs:
        return
    starter_ids = [definition.id for definition in starter_defs]
    ItemInstance.query.filter(ItemInstance.template_id.in_(starter_ids)).delete(synchronize_session=False)
    for definition in starter_defs:
        db.session.delete(definition)
    db.session.commit()


def get_membership(user: User, lobby_id: Optional[int]) -> Optional[LobbyMember]:
    if not lobby_id:
        return None
    return LobbyMember.query.filter_by(lobby_id=lobby_id, user_id=user.id).first()


def is_master(user: User, lobby_id: Optional[int]) -> bool:
    if user.is_admin:
        return True
    membership = get_membership(user, lobby_id)
    if membership and membership.role == 'master':
        return True
    lobby = Lobby.query.get(lobby_id) if lobby_id else None
    return bool(lobby and lobby.admin_id == user.id)


def can_view_inventory(current: User, target_user_id: int, lobby_id: Optional[int]) -> bool:
    if current.id == target_user_id or current.is_admin:
        return True
    membership = get_membership(current, lobby_id)
    if not membership or membership.role not in {'master', 'spectator'}:
        return False
    target_membership = LobbyMember.query.filter_by(lobby_id=lobby_id, user_id=target_user_id).first()
    return target_membership is not None


def can_edit_inventory(current: User, target_user_id: int, lobby_id: Optional[int]) -> bool:
    membership = get_membership(current, lobby_id)
    if membership and membership.role == 'spectator':
        return False
    return current.id == target_user_id or is_master(current, lobby_id)


def get_bag_instance(owner_id: int, bag_id: int) -> Optional[ItemInstance]:
    if not bag_id:
        return None
    bag_instance = ItemInstance.query.get(bag_id)
    if not bag_instance or bag_instance.owner_id != owner_id:
        return None
    if bag_instance.container_i not in EQUIPMENT_GRIDS:
        return None
    if not bag_instance.definition or not bag_instance.definition.is_cloth:
        return None
    if not bag_instance.definition.bag_width or not bag_instance.definition.bag_height:
        return None
    return bag_instance


def container_size(container_id: str) -> Optional[tuple[int, int]]:
    if container_id == 'hands':
        return HANDS_GRID_WIDTH, HANDS_GRID_HEIGHT
    if container_id.startswith('fast:'):
        belt_id = parse_int(container_id.split(':', 1)[1], 0)
        belt_instance = ItemInstance.query.get(belt_id)
        if not belt_instance:
            return None
        if belt_instance.container_i != 'equip_belt':
            return None
        if not belt_instance.definition or not belt_instance.definition.item_type or belt_instance.definition.item_type.name != 'belt':
            return None
        fast_w = belt_instance.definition.fast_w or 0
        fast_h = belt_instance.definition.fast_h or 0
        if fast_w <= 0 or fast_h <= 0:
            return None
        return fast_w, fast_h
    if container_id in EQUIPMENT_GRIDS:
        return EQUIPMENT_GRIDS[container_id]
    if container_id in SPECIAL_GRIDS:
        return SPECIAL_GRIDS[container_id]
    if container_id.startswith('bag:'):
        bag_id = parse_int(container_id.split(':', 1)[1], 0)
        instance = ItemInstance.query.get(bag_id)
        bag_instance = get_bag_instance(instance.owner_id if instance else 0, bag_id)
        if bag_instance:
            return bag_instance.definition.bag_width, bag_instance.definition.bag_height
        return None
    return None


def container_label(container_id: str) -> str:
    if container_id.startswith('bag:'):
        return 'Cloth Bag'
    return CONTAINER_LABELS.get(container_id, container_id)


def shop_container_definition(owner_id: int, container_id: str) -> Optional[dict]:
    if container_id == 'hands':
        return {
            'id': container_id,
            'label': container_label(container_id),
            'w': HANDS_GRID_WIDTH,
            'h': HANDS_GRID_HEIGHT,
        }
    if container_id in EQUIPMENT_GRIDS:
        width, height = EQUIPMENT_GRIDS[container_id]
        return {
            'id': container_id,
            'label': container_label(container_id),
            'w': width,
            'h': height,
        }
    if container_id in SPECIAL_GRIDS:
        width, height = SPECIAL_GRIDS[container_id]
        return {
            'id': container_id,
            'label': container_label(container_id),
            'w': width,
            'h': height,
        }
    if container_id.startswith('bag:'):
        bag_id = parse_int(container_id.split(':', 1)[1], 0)
        bag_instance = get_bag_instance(owner_id, bag_id)
        if not bag_instance:
            return None
        return {
            'id': container_id,
            'label': f'{bag_instance.definition.name} Bag',
            'w': bag_instance.definition.bag_width,
            'h': bag_instance.definition.bag_height,
        }
    if container_id.startswith('fast:'):
        belt_id = parse_int(container_id.split(':', 1)[1], 0)
        belt_instance = ItemInstance.query.get(belt_id)
        if (
            not belt_instance
            or belt_instance.owner_id != owner_id
            or belt_instance.container_i != 'equip_belt'
            or not belt_instance.definition
            or not belt_instance.definition.item_type
            or belt_instance.definition.item_type.name != 'belt'
        ):
            return None
        fast_w = belt_instance.definition.fast_w or 0
        fast_h = belt_instance.definition.fast_h or 0
        if fast_w <= 0 or fast_h <= 0:
            return None
        return {
            'id': container_id,
            'label': f'Fast Slot ({belt_instance.definition.name})',
            'w': fast_w,
            'h': fast_h,
        }
    return None


def build_instance_payload(
    instance: ItemInstance,
    viewer: Optional[User],
    lobby_id: Optional[int],
) -> dict:
    definition = instance.definition
    effective_amount = max(instance.amount or 0, 0)
    max_amount = normalized_max_amount(definition)
    stackable = stackable_type(definition)
    durability_enabled = has_durability(definition)
    visible_custom_description = None
    if viewer and (viewer.id == instance.owner_id or is_master(viewer, lobby_id)):
        visible_custom_description = instance.custom_description
    max_durability = None
    current_durability = None
    if durability_enabled:
        max_durability = max(definition.max_durability or 0, 0)
        if instance.str_current is None:
            current_durability = max_durability
        else:
            current_durability = min(max(instance.str_current, 0), max_durability)
    return {
        'id': instance.id,
        'template_id': definition.id,
        'owner_id': instance.owner_id,
        'name': instance.custom_name or definition.name,
        'base_name': definition.name,
        'custom_name': instance.custom_name,
        'type': definition.item_type.name if definition.item_type else 'misc',
        'type_id': definition.type_id,
        'quality': definition.quality,
        'grade': definition.grade,
        'grade_label': grade_label(definition.grade),
        'description': definition.description,
        'custom_description': visible_custom_description,
        'image_path': f'/api/items/{instance.id}/photo?lobby_id={lobby_id or 0}&v={photo_version(definition)}',
        'show_icon': bool(definition.show_icon),
        'is_cloth': bool(definition.is_cloth),
        'size': {'w': definition.w, 'h': definition.h},
        'rotatable': True,
        'stackable': stackable,
        'max_stack': max_amount,
        'weight': definition.weight,
        'max_durability': max_durability,
        'str_current': current_durability,
        'has_durability': durability_enabled,
        'amount': effective_amount,
        'container_id': instance.container_i,
        'pos_x': instance.pos_x,
        'pos_y': instance.pos_y,
        'rotated': normalize_rotation_value(instance.rotated),
        'version': instance.version,
        'ammo_type': definition.ammo_type,
        'armor_class': {
            'part': definition.armor_class_part,
            'min': definition.armor_class_min,
            'max': definition.armor_class_max,
            'ac': definition.armor_ac,
            'weight_class': definition.armor_weight_class or 'light',
            'coverage': definition_coverage(definition),
        },
    }


def build_inventory_payload(
    user: Optional[User],
    lobby_id: Optional[int],
    viewer: Optional[User] = None,
) -> dict:
    if not user:
        return {
            'user': None,
            'containers': [],
            'items': [],
            'weight': {'current': 0, 'capacity': 5},
            'permissions': {'can_edit': False, 'is_master': False},
        }
    membership = get_membership(user, lobby_id)
    viewer = viewer or user
    instances = ItemInstance.query.options(joinedload(ItemInstance.definition).joinedload(ItemDefinition.item_type)).filter_by(owner_id=user.id).all()
    # Legacy SQLite databases can contain dangling definition IDs.
    # Preserve these rows for repair without attempting to place or serialize them.
    missing = [row.id for row in instances if row.definition is None]
    if missing:
        app.logger.warning('Inventory user=%s missing definitions for instances=%s', user.id, missing)
        instances = [row for row in instances if row.definition is not None]
    dirty_instances = False
    for instance in instances:
        container_id = instance.container_i or 'hands'
        pos_x = instance.pos_x
        pos_y = instance.pos_y
        rotation = normalize_rotation_value(instance.rotated)
        target_container = container_id if container_size(container_id) else None
        needs_reposition = False
        if pos_x is None or pos_y is None:
            needs_reposition = True
        elif pos_x < 1 or pos_y < 1:
            needs_reposition = True
        elif not container_size(container_id):
            needs_reposition = True
        else:
            valid, _reason = can_place_item(instance, container_id, pos_x, pos_y, rotation)
            if not valid:
                needs_reposition = True
        if needs_reposition:
            placement = find_preferred_placement(instance, user.id, prefer_container=target_container)
            auto_pos = None
            if placement:
                target_container, x, y, rotation = placement
                auto_pos = (x, y, rotation)
            if auto_pos:
                instance.container_i = target_container
                instance.pos_x, instance.pos_y, instance.rotated = auto_pos
                instance.version += 1
                dirty_instances = True
            elif inventory_logger.handlers:
                inventory_logger.error(
                    'No space to auto-place item %s in %s',
                    instance.id,
                    target_container,
                )
    if dirty_instances:
        db.session.commit()
    containers = [
        {
            'id': 'hands',
            'label': container_label('hands'),
            'w': HANDS_GRID_WIDTH,
            'h': HANDS_GRID_HEIGHT,
        },
    ]
    for container_id, (width, height) in EQUIPMENT_GRIDS.items():
        containers.append({
            'id': container_id,
            'label': container_label(container_id),
            'w': width,
            'h': height,
        })
    for container_id, (width, height) in SPECIAL_GRIDS.items():
        containers.append({
            'id': container_id,
            'label': container_label(container_id),
            'w': width,
            'h': height,
        })
    cloth_bags = []
    for instance in instances:
        definition = instance.definition
        if (
            instance.container_i in EQUIPMENT_GRIDS
            and definition.is_cloth
            and (definition.bag_width or 0) > 0
            and (definition.bag_height or 0) > 0
        ):
            cloth_bags.append(instance)
    for bag_instance in cloth_bags:
        containers.append({
            'id': f'bag:{bag_instance.id}',
            'label': f'{bag_instance.definition.name} Bag',
            'w': bag_instance.definition.bag_width,
            'h': bag_instance.definition.bag_height,
            'is_bag': True,
            'bag_instance_id': bag_instance.id,
            'bag_broken': bool(
                bag_instance.definition.is_cloth
                and has_durability(bag_instance.definition)
                and (bag_instance.str_current or 0) <= 0
            ),
        })
    belt_instances = []
    for instance in instances:
        definition = instance.definition
        if instance.container_i != 'equip_belt':
            continue
        if not definition.item_type or definition.item_type.name != 'belt':
            continue
        fast_w = definition.fast_w or 0
        fast_h = definition.fast_h or 0
        if fast_w <= 0 or fast_h <= 0:
            continue
        belt_instances.append(instance)
    for belt_instance in belt_instances:
        containers.append({
            'id': f'fast:{belt_instance.id}',
            'label': f'Fast Slot ({belt_instance.definition.name})',
            'w': belt_instance.definition.fast_w,
            'h': belt_instance.definition.fast_h,
            'is_fast': True,
            'belt_instance_id': belt_instance.id,
            'belt_name': belt_instance.definition.name,
        })
    items_payload = []
    for instance in instances:
        items_payload.append(build_instance_payload(instance, viewer, lobby_id))
    current_weight = compute_inventory_weight(instances, user_id=user.id, log_context='payload')
    inventory_debug = os.environ.get(INVENTORY_DEBUG_ENV, '').strip() in {'1', 'true', 'yes'}
    permissions = {
        'can_edit': can_edit_inventory(viewer, user.id, lobby_id),
        'is_master': is_master(viewer, lobby_id),
    }
    if lobby_id and is_master(viewer, lobby_id):
        recompute_character_formulas(lobby_id, user.id, actor_id=viewer.id)
    stats = ensure_character_stats(user.id)
    attributes = ensure_character_attributes(user.id)
    derived_stats = compute_character_derived_stats(user, stats, attributes)
    if stats.ki_current != derived_stats['ki_current']:
        stats.ki_current = max(derived_stats['ki_current'], 0)
        db.session.commit()
    capacity = compute_weight_capacity(attributes)
    if inventory_debug:
        inventory_logger.debug(
            'Inventory payload user=%s instances=%s current=%.2f',
            user.id,
            len(instances),
            current_weight,
        )
        inventory_logger.debug(
            'Inventory payload weight user=%s current=%.2f',
            user.id,
            current_weight,
        )
    return {
        'user': {
            'id': user.id,
            'name': user.nickname,
            'character_class': user.character_class or '???',
        },
        'containers': containers,
        'items': items_payload,
        'weight': {'current': round(current_weight, 2), 'capacity': capacity,
                   'maximum': compute_max_carry_weight(attributes, capacity=capacity)},
        'permissions': permissions,
        'body_armor': build_body_armor_payload(user.id, lobby_id, viewer, instances=instances, attributes=attributes),
        'stats': {
            'strength': stats.strength,
            'hp_current': stats.hp_current,
            'hp_max': stats.hp_max,
            'mana_current': stats.mana_current,
            'mana_max': stats.mana_max,
            'ki_current': stats.ki_current,
            'ki_max': derived_stats['ki_max'],
            'speed': derived_stats['speed'],
            'armor_class': stats.armor_class,
            'hungry': stats.hungry,
            'hp_head': stats.hp_head,
            'hp_torso': stats.hp_torso,
            'hp_belly': stats.hp_belly,
            'hp_left_arm': stats.hp_left_arm,
            'hp_right_arm': stats.hp_right_arm,
            'hp_left_leg': stats.hp_left_leg,
            'hp_right_leg': stats.hp_right_leg,
            'blood': stats.blood,
            'reason': stats.reason,
        },
        'attributes': build_attributes_payload(user.id, viewer, lobby_id),
    }


def build_transfer_players(lobby_id: Optional[int]) -> list[dict]:
    if not lobby_id:
        return []
    lobby = Lobby.query.get(lobby_id)
    if not lobby:
        return []
    return [
        {'id': member.user.id, 'name': member.user.nickname, 'role': member.role}
        for member in lobby.members
        if member.user
    ]


def item_dimensions(definition: ItemDefinition, rotated: int) -> tuple[int, int]:
    width = definition.w
    height = definition.h
    if normalize_rotation_value(rotated) == 1:
        return height, width
    return width, height


def normalize_rotation(definition: ItemDefinition, rotated: Optional[int]) -> int:
    return normalize_rotation_value(rotated)


def get_container_items(
    owner_id: int,
    container_id: str,
    exclude_id: Optional[int] = None,
) -> list[ItemInstance]:
    query = ItemInstance.query.filter_by(
        owner_id=owner_id,
        container_i=container_id,
    )
    if exclude_id:
        query = query.filter(ItemInstance.id != exclude_id)
    return query.all()


def is_container_allowed(
    instance: ItemInstance,
    container_id: str,
    owner_id: int,
) -> tuple[bool, str]:
    if container_id == 'hands':
        return True, ''
    if container_id.startswith('fast:'):
        belt_id = parse_int(container_id.split(':', 1)[1], 0)
        belt_instance = ItemInstance.query.get(belt_id)
        if not belt_instance or belt_instance.owner_id != owner_id:
            return False, 'invalid_belt'
        if belt_instance.container_i != 'equip_belt':
            return False, 'invalid_belt'
        if not belt_instance.definition or not belt_instance.definition.item_type or belt_instance.definition.item_type.name != 'belt':
            return False, 'invalid_belt'
        fast_w = belt_instance.definition.fast_w or 0
        fast_h = belt_instance.definition.fast_h or 0
        if fast_w <= 0 or fast_h <= 0:
            return False, 'invalid_belt'
        return True, ''
    if container_id.startswith('bag:'):
        backpack_id = container_id.split(':', 1)[1]
        bag_instance = get_bag_instance(owner_id, parse_int(backpack_id, 0))
        if not bag_instance or str(bag_instance.id) != backpack_id:
            return False, 'missing_backpack'
        return True, ''
    if container_id in EQUIPMENT_GRIDS or container_id in SPECIAL_GRIDS:
        allowed_types = CONTAINER_ALLOWED_TYPES.get(container_id)
        if allowed_types and (not instance.definition.item_type or instance.definition.item_type.name not in allowed_types):
            return False, 'type_mismatch'
        return True, ''
    return False, 'invalid_container'


def can_place_item(
    instance: ItemInstance,
    container_id: str,
    pos_x: int,
    pos_y: int,
    rotated: int,
) -> tuple[bool, Optional[str]]:
    size = container_size(container_id)
    if not size:
        return False, 'invalid_container'
    width, height = size
    item_w, item_h = item_dimensions(instance.definition, rotated)
    if pos_x < 1 or pos_y < 1:
        return False, 'out_of_bounds'
    if pos_x + item_w - 1 > width or pos_y + item_h - 1 > height:
        return False, 'out_of_bounds'
    occupied = set()
    for other in get_container_items(instance.owner_id, container_id, exclude_id=instance.id):
        if other.definition is None or other.pos_x is None or other.pos_y is None:
            continue
        other_rotated = normalize_rotation_value(other.rotated)
        other_w, other_h = item_dimensions(other.definition, other_rotated)
        for dx in range(other_w):
            for dy in range(other_h):
                occupied.add((other.pos_x + dx, other.pos_y + dy))
    for dx in range(item_w):
        for dy in range(item_h):
            if (pos_x + dx, pos_y + dy) in occupied:
                return False, 'overlap'
    return True, None


def find_first_fit(
    instance: ItemInstance,
    container_id: str,
    rotated: int,
) -> Optional[tuple[int, int]]:
    size = container_size(container_id)
    if not size:
        return None
    width, height = size
    item_w, item_h = item_dimensions(instance.definition, rotated)
    for y in range(1, height - item_h + 2):
        for x in range(1, width - item_w + 2):
            valid, _reason = can_place_item(instance, container_id, x, y, rotated)
            if valid:
                return x, y
    return None


@app.errorhandler(AuthError)
def handle_auth_error(_error):
    flash('Будь ласка, увійдіть у свій акаунт.', 'warning')
    return redirect(url_for('log_in'))


@app.errorhandler(IntegrityError)
def handle_integrity_error(_error):
    db.session.rollback()
    flash('Не вдалося зберегти зміни. Спробуйте ще раз.', 'danger')
    return redirect(request.referrer or url_for('index'))


@app.route('/')
@app.route('/index')
def index():
    user = current_user()
    ability = None
    # Skill browsing already requires authentication; do not expose it to guests.
    if user:
        eligible = (db.session.query(SkillDefinition, SkillCategory.name.label('class_name'))
                    .join(SkillBranch, SkillDefinition.branch_id == SkillBranch.id)
                    .join(SkillSubclass, SkillBranch.subclass_id == SkillSubclass.id)
                    .join(SkillCategory, SkillSubclass.category_id == SkillCategory.id)
                    .filter(SkillDefinition.is_enabled.is_(True), SkillCategory.sort_order.in_((1, 2, 3, 4, 5))))
        count = eligible.count()
        if count:
            skill, class_name = eligible.order_by(SkillDefinition.id).offset(random.randrange(count)).first()
            ability = {'name': skill.name, 'class_name': class_name, 'description': skill.description,
                       'level': skill.level_key, 'type': skill.ability_type, 'cost': skill.cost_int,
                       'distance_type': skill.distance_type, 'distance': skill.distance_int,
                       'components': skill.components, 'cast_time': skill.cast_time_seconds,
                       'duration': skill.duration_seconds}
    response = app.make_response(render_template('index.html', user=user, featured_ability=ability))
    response.headers['Cache-Control'] = 'no-store'
    return response


@app.route('/profile/<int:user_id>')
def public_profile(user_id: int):
    account = User.query.filter_by(id=user_id).first()
    if account is None:
        abort(404)
    return render_template('public_profile.html', user=current_user(), account=account)


@app.route('/profile', methods=['GET', 'POST'])
def profile():
    user = require_user()

    if request.method == 'POST':
        description = limit_text(request.form.get('description'), PROFILE_DESCRIPTION_MAX_LENGTH)
        user.description = description or None
        db.session.commit()
        flash('Профіль оновлено.', 'success')
        return redirect(url_for('profile'))

    return render_template('profile.html', user=user)


@app.route('/profile/nickname', methods=['POST'])
def update_profile_nickname():
    user = require_user()
    normalized_nickname = normalize_nickname(request.form.get('nickname', ''))

    if not normalized_nickname:
        flash('Нікнейм не може бути порожнім.', 'danger')
        return redirect(url_for('profile'))
    if not NICKNAME_REGEX.fullmatch(normalized_nickname):
        flash('Нікнейм має бути 3-30 символів: літери, цифри, _ або -.', 'danger')
        return redirect(url_for('profile'))
    if user.nickname == normalized_nickname:
        flash('No changes', 'info')
        return redirect(url_for('profile'))

    existing_user = User.query.filter(
        func.lower(User.nickname) == normalized_nickname.lower(),
        User.id != user.id,
    ).first()
    if existing_user:
        flash('Цей нікнейм вже зайнятий.', 'danger')
        return redirect(url_for('profile'))

    user.nickname = normalized_nickname
    try:
        db.session.commit()
        flash('Нікнейм успішно оновлено.', 'success')
    except IntegrityError:
        db.session.rollback()
        flash('Цей нікнейм вже зайнятий. Спробуйте інший.', 'danger')
    return redirect(url_for('profile'))


@app.route('/profile/avatar', methods=['POST'])
def update_profile_avatar():
    user = require_user()
    avatar_file = request.files.get('avatar')
    error = validate_avatar_upload(avatar_file)
    if error:
        flash(error, 'danger')
        return redirect(url_for('profile'))

    avatar_path = save_upload(avatar_file, AVATAR_UPLOAD_SUBDIR, f'user{user.id}')
    if not avatar_path:
        flash('Не вдалося зберегти аватар.', 'danger')
        return redirect(url_for('profile'))

    old_avatar = normalize_user_image_path(user.userImage)
    user.userImage = avatar_path
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        safe_delete_avatar_if_orphan(avatar_path)
        flash('Не вдалося оновити аватар. Спробуйте ще раз.', 'danger')
        return redirect(url_for('profile'))

    safe_delete_avatar_if_orphan(old_avatar, excluding_user_id=user.id)
    mirror_avatar(avatar_path)
    flash('Аватар успішно оновлено.', 'success')
    return redirect(url_for('profile'))


@app.route('/profile/avatar/remove', methods=['POST'])
def remove_profile_avatar():
    user = require_user()
    old_avatar = user.userImage
    user.userImage = None
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        flash('Не вдалося видалити аватар.', 'danger')
        return redirect(url_for('profile'))
    safe_delete_avatar_if_orphan(old_avatar)
    return redirect(url_for('profile'))


@app.route('/admin/users', methods=['GET', 'POST'])
def admin_users_page():
    user = current_user()
    if not user:
        flash('Будь ласка, увійдіть у свій акаунт.', 'warning')
        return redirect(url_for('log_in'))
    if not user.is_admin:
        flash('Доступ лише для адміністратора.', 'danger')
        return redirect(url_for('index'))

    security_unlocked = bool(session.get(ADMIN_PANEL_UNLOCK_SESSION_KEY, False))

    if request.method == 'POST':
        action = (request.form.get('action') or 'delete').strip().lower()

        if action == 'unlock_security':
            entered_code = request.form.get('security_code', '').strip()
            if entered_code == ADMIN_PANEL_SECURITY_CODE:
                session[ADMIN_PANEL_UNLOCK_SESSION_KEY] = True
                flash('Режим підвищеного доступу активовано.', 'success')
            else:
                session.pop(ADMIN_PANEL_UNLOCK_SESSION_KEY, None)
                flash('Невірний код безпеки.', 'danger')
            return redirect(url_for('admin_users_page'))

        if action == 'lock_security':
            session.pop(ADMIN_PANEL_UNLOCK_SESSION_KEY, None)
            flash('Режим підвищеного доступу вимкнено.', 'info')
            return redirect(url_for('admin_users_page'))

        target_id = parse_optional_int(request.form.get('user_id'))
        if not target_id:
            flash('Не вдалося визначити акаунт для видалення.', 'danger')
            return redirect(url_for('admin_users_page'))

        target_user = User.query.get(target_id)
        if not target_user:
            flash('Користувача не знайдено.', 'warning')
            return redirect(url_for('admin_users_page'))

        if target_user.id == user.id:
            flash('Ви не можете видалити власний акаунт.', 'warning')
            return redirect(url_for('admin_users_page'))

        if target_user.is_admin and not security_unlocked:
            flash('Іншого адміністратора не можна видаляти через цю панель.', 'warning')
            return redirect(url_for('admin_users_page'))

        try:
            old_avatar = target_user.userImage
            ProfileSkillState.query.filter_by(profile_id=target_user.id).delete()
            CharacterStats.query.filter_by(user_id=target_user.id).delete()
            CharacterAttributes.query.filter_by(user_id=target_user.id).delete()
            CharacterStatFormula.query.filter_by(character_id=target_user.id).delete()
            CharacterFormula.query.filter_by(user_id=target_user.id).delete()
            CharacterNote.query.filter_by(user_id=target_user.id).delete()
            ChatMessage.query.filter_by(user_id=target_user.id).delete()
            ItemInstance.query.filter_by(owner_id=target_user.id).delete()
            db.session.delete(target_user)
            db.session.commit()
            safe_delete_avatar_if_orphan(old_avatar)
            flash('Акаунт успішно видалено.', 'success')
        except SQLAlchemyError:
            db.session.rollback()
            flash('Не вдалося видалити акаунт. Спробуйте ще раз.', 'danger')

        return redirect(url_for('admin_users_page'))

    page = parse_int(request.args.get('page'), 1, minimum=1)
    users = User.query.order_by(User.id.asc()).paginate(page=page, per_page=40, error_out=False)
    return render_template(
        'admin_users.html',
        user=user,
        users=users.items,
        pagination=users,
        security_unlocked=bool(session.get(ADMIN_PANEL_UNLOCK_SESSION_KEY, False)),
    )


@app.route('/signup/request', methods=['POST'])
def signup_request_api():
    cleanup_expired_pending_signups()
    payload = request.get_json(silent=True) or {}
    email = (payload.get('email') or '').strip().lower()
    nickname = limit_text(payload.get('nickname'), NICKNAME_MAX_LENGTH)
    password = payload.get('password') or ''
    admin_code = (payload.get('admin_code') or '').strip()

    generic = {'ok': True, 'message': GENERIC_SIGNUP_REQUEST_MESSAGE}

    rate_limited = _enforce_signup_rate_limits(email, verify=False)
    if rate_limited:
        _, status = rate_limited
        return jsonify(generic), status

    if not email or not nickname or not password:
        return jsonify(generic), 200
    if not _is_valid_email(email) or not _password_is_valid(password):
        return jsonify(generic), 200

    if User.query.filter_by(email=email).first() or User.query.filter_by(nickname=nickname).first():
        app.logger.info('Signup request ignored due to existing account/nickname: email=%s', email)
        return jsonify(generic), 200

    otp_ok, _ = _otp_request(email)
    if otp_ok:
        _upsert_pending_signup(email, nickname, password, admin_code)
    else:
        app.logger.warning('Signup OTP request failed internally for email=%s', email)

    return jsonify(generic), 200


@app.route('/signup/verify', methods=['POST'])
def signup_verify_api():
    cleanup_expired_pending_signups()
    payload = request.get_json(silent=True) or {}
    email = (payload.get('email') or '').strip().lower()
    code = (payload.get('code') or '').strip()

    rate_limited = _enforce_signup_rate_limits(email, verify=True)
    if rate_limited:
        _, status = rate_limited
        return jsonify({'ok': False, 'message': GENERIC_SIGNUP_VERIFY_ERROR}), status

    if not email or not code or not _is_valid_email(email):
        return jsonify({'ok': False, 'message': GENERIC_SIGNUP_VERIFY_ERROR}), 400

    pending = PendingSignup.query.filter_by(email=email).first()
    if not pending or pending.expires_at <= datetime.utcnow():
        if pending:
            db.session.delete(pending)
            db.session.commit()
        return jsonify({'ok': False, 'message': GENERIC_SIGNUP_VERIFY_ERROR}), 400

    verified, otp_status = _otp_verify(email, code)
    if not verified:
        if otp_status == 429:
            return jsonify({'ok': False, 'message': GENERIC_SIGNUP_VERIFY_ERROR}), 429
        return jsonify({'ok': False, 'message': GENERIC_SIGNUP_VERIFY_ERROR}), 400

    new_user = _create_user_from_pending(pending)
    if not new_user:
        return jsonify({'ok': False, 'message': GENERIC_SIGNUP_VERIFY_ERROR}), 400

    clear_admin_session()
    session['user_id'] = new_user.id
    new_user.is_online = True
    new_user.last_seen = datetime.utcnow()
    db.session.commit()

    return jsonify({'ok': True, 'message': 'Signup verified.'}), 200


@app.route('/SignUp', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        nickname = limit_text(request.form.get('nickname'), NICKNAME_MAX_LENGTH)
        password = request.form.get('password', '')
        admin_code = request.form.get('admin_code', '').strip()

        if not email or not nickname or not password:
            flash('Заповніть усі поля для реєстрації.', 'danger')
            return redirect(url_for('register'))
        if not _is_valid_email(email):
            flash('Некоректний email.', 'danger')
            return redirect(url_for('register'))
        if not _password_is_valid(password):
            flash('Пароль має містити щонайменше 8 символів.', 'danger')
            return redirect(url_for('register'))
        if User.query.filter_by(email=email).first() or User.query.filter_by(nickname=nickname).first():
            flash('Акаунт з такими даними вже існує.', 'danger')
            return redirect(url_for('register'))

        otp_ok, _ = _otp_request(email)
        if not otp_ok:
            flash('Unable to send code, try later.', 'danger')
            return redirect(url_for('register'))

        cleanup_expired_pending_signups()
        _upsert_pending_signup(email, nickname, password, admin_code)
        session['pending_email'] = email
        session['pending_nickname'] = nickname
        flash('Код підтвердження надіслано на вашу пошту.', 'info')
        return redirect(url_for('sign_up_verify'))

    return render_template('sign_up.html', user=current_user())


@app.route('/SignUpVerify', methods=['GET', 'POST'])
def sign_up_verify():
    cleanup_expired_pending_signups()
    email = (session.get('pending_email') or request.args.get('email') or '').strip().lower()
    if not email:
        flash('Спочатку заповніть форму реєстрації.', 'warning')
        return redirect(url_for('register'))

    pending = PendingSignup.query.filter_by(email=email).first()
    if not pending or pending.expires_at <= datetime.utcnow():
        if pending:
            db.session.delete(pending)
            db.session.commit()
        session.pop('pending_email', None)
        session.pop('pending_nickname', None)
        flash('Сесія реєстрації завершилась. Спробуйте ще раз.', 'warning')
        return redirect(url_for('register'))

    if request.method == 'POST':
        code = (request.form.get('code') or '').strip()
        if not code:
            flash('Введіть код підтвердження.', 'danger')
            return render_template('sign_up_verify.html', user=current_user(), pending_email=email)

        verified, otp_status = _otp_verify(email, code)
        if not verified:
            if otp_status == 429:
                flash('Забагато спроб. Спробуйте пізніше.', 'danger')
            else:
                flash('Invalid code or expired. Try again.', 'danger')
            return render_template('sign_up_verify.html', user=current_user(), pending_email=email)

        new_user = _create_user_from_pending(pending)
        if not new_user:
            flash('Сесія реєстрації недійсна. Спробуйте ще раз.', 'danger')
            return redirect(url_for('register'))

        session.pop('pending_email', None)
        session.pop('pending_nickname', None)
        clear_admin_session()
        session['user_id'] = new_user.id
        new_user.is_online = True
        new_user.last_seen = datetime.utcnow()
        db.session.commit()
        flash('Реєстрацію завершено успішно.', 'success')
        return redirect(url_for('profile'))

    return render_template('sign_up_verify.html', user=current_user(), pending_email=email)


@app.route('/SignUpResend', methods=['POST'])
def sign_up_resend():
    cleanup_expired_pending_signups()
    email = (session.get('pending_email') or '').strip().lower()
    if not email:
        flash('Сесія реєстрації не знайдена. Почніть спочатку.', 'warning')
        return redirect(url_for('register'))

    pending = PendingSignup.query.filter_by(email=email).first()
    if not pending or pending.expires_at <= datetime.utcnow():
        if pending:
            db.session.delete(pending)
            db.session.commit()
        session.pop('pending_email', None)
        session.pop('pending_nickname', None)
        flash('Сесія реєстрації завершилась. Почніть ще раз.', 'warning')
        return redirect(url_for('register'))

    otp_ok, _ = _otp_request(email)
    if not otp_ok:
        flash('Unable to send code, try later.', 'danger')
        return redirect(url_for('sign_up_verify'))

    pending.expires_at = datetime.utcnow() + timedelta(minutes=PENDING_SIGNUP_TTL_MINUTES)
    db.session.commit()
    flash('If valid, code resent.', 'info')
    return redirect(url_for('sign_up_verify'))


@app.route('/LogIn', methods=['GET', 'POST'])
def log_in():
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')

        user = User.query.filter_by(email=email).first()
        if user and user.status == 'ACTIVE' and check_password_hash(user.password, password):
            clear_admin_session()
            session['user_id'] = user.id
            user.is_online = True
            user.last_seen = datetime.utcnow()
            db.session.commit()
            flash('Вхід успішний!', 'success')
            return redirect(url_for('profile'))

        flash('Неправильний email або пароль!', 'danger')

    return render_template('log_in.html', user=current_user())


@app.route('/LogOut')
def log_out():
    user = current_user()
    if user:
        user.is_online = False
        user.last_seen = datetime.utcnow()
        db.session.commit()
    clear_admin_session()
    session.pop('user_id', None)
    flash('Ви вийшли з акаунту.', 'info')
    return redirect(url_for('index'))


@app.route('/rules')
def rules_page():
    user = current_user()
    categories = RuleCategory.query.order_by(RuleCategory.sort_order.asc(), RuleCategory.id.asc()).all()
    cards = RuleCard.query.order_by(RuleCard.sort_order.asc(), RuleCard.id.asc()).all()
    cards_by_category: dict[int, list[dict[str, object]]] = {category.id: [] for category in categories}
    for card in cards:
        if card.category_id in cards_by_category:
            cards_by_category[card.category_id].append(serialize_rule_card(card))
    return render_template(
        'rules.html',
        user=user,
        is_admin=bool(user and user.is_admin),
        rules_payload={
            'categories': [
                {
                    **serialize_rule_category(category),
                    'cards': cards_by_category.get(category.id, []),
                }
                for category in categories
            ],
        },
    )


@app.route('/Lobby', methods=['GET', 'POST'])
def lobby_page():
    user = require_user()

    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'create':
            if not user.is_admin:
                flash('Лише адміністратор може створювати лобі.', 'danger')
            else:
                name = limit_text(request.form.get('name', 'Нове лобі'), 80) or 'Нове лобі'
                access_key = secrets.token_hex(3).upper()
                lobby = Lobby(name=name, access_key=access_key, admin=user)
                db.session.add(lobby)
                db.session.flush()
                db.session.add(LobbyMember(lobby=lobby, user=user, role='master'))
                db.session.commit()
                flash(f'Лобі створено! Ключ доступу: {access_key}', 'success')

        elif action == 'join':
            access_key = request.form.get('access_key', '').strip().upper()
            lobby = Lobby.query.filter_by(access_key=access_key).first()
            if not lobby:
                flash('Лобі з таким ключем не знайдено.', 'danger')
            else:
                membership = LobbyMember.query.filter_by(lobby_id=lobby.id, user_id=user.id).first()
                if membership:
                    flash('Ви вже в цьому лобі.', 'info')
                else:
                    db.session.add(LobbyMember(lobby=lobby, user=user, role='player'))
                    db.session.commit()
                    flash('Ви приєдналися до лобі!', 'success')

        elif action == 'leave':
            lobby_id = parse_int(request.form.get('lobby_id'), 0)
            membership = LobbyMember.query.filter_by(lobby_id=lobby_id, user_id=user.id).first()
            if membership and membership.lobby.admin_id != user.id:
                db.session.delete(membership)
                db.session.commit()
                flash('Ви вийшли з лобі.', 'info')

        elif action == 'kick':
            lobby_id = parse_int(request.form.get('lobby_id'), 0)
            member_id = parse_int(request.form.get('member_id'), 0)
            lobby = db.session.get(Lobby, lobby_id)
            member = LobbyMember.query.filter_by(id=member_id, lobby_id=lobby_id).first()
            if not lobby or not member:
                flash('Учасника не знайдено в цьому лобі.', 'warning')
            elif not is_master(user, lobby_id):
                return jsonify({'error': 'forbidden'}), 403
            elif member.user_id in {lobby.admin_id, user.id}:
                flash('Власника лобі та себе виключати не можна.', 'warning')
            else:
                # Membership is separate from all character and inventory records.
                db.session.delete(member)
                db.session.commit()
                check = ACTIVE_SKILL_CHECKS.get(lobby_id)
                if check and check.target_user_id == member.user_id:
                    ACTIVE_SKILL_CHECKS.pop(lobby_id, None)
                shop = ACTIVE_SHOPS.get(lobby_id)
                if shop and shop.owner_id == member.user_id:
                    ACTIVE_SHOPS.pop(lobby_id, None)
                flash('Гравця виключено. Його дані збережено, він може приєднатися знову.', 'success')

        elif action == 'set_role':
            lobby_id = parse_int(request.form.get('lobby_id'), 0)
            member_id = parse_int(request.form.get('member_id'), 0)
            role = request.form.get('role', 'player')
            lobby = Lobby.query.get(lobby_id)
            member = LobbyMember.query.get(member_id)
            if lobby and member and lobby.admin_id == user.id and member.lobby_id == lobby.id:
                if member.user_id == lobby.admin_id:
                    flash('Роль власника лобі змінювати не можна.', 'warning')
                elif role in {'master', 'player', 'spectator'}:
                    member.role = role
                    db.session.commit()
                    flash('Роль учасника оновлено.', 'success')

        elif action == 'delete_lobby':
            lobby_id = parse_int(request.form.get('lobby_id'), 0)
            lobby = Lobby.query.get(lobby_id)
            if lobby and lobby.admin_id == user.id:
                db.session.delete(lobby)
                db.session.commit()
                flash('Лобі видалено.', 'info')

        return redirect(url_for('lobby_page'))

    owned_lobbies = Lobby.query.filter_by(admin_id=user.id).order_by(Lobby.created_at.desc()).all()
    member_lobbies = LobbyMember.query.filter_by(user_id=user.id).all()
    inventory_payloads = {}
    transfer_players = {}
    for membership in member_lobbies:
        lobby = membership.lobby
        if not lobby:
            continue
        inventory_payloads[str(lobby.id)] = build_inventory_payload(user, lobby.id, viewer=user)
        transfer_players[str(lobby.id)] = build_transfer_players(lobby.id)

    return render_template(
        'Lobby.html',
        user=user,
        owned_lobbies=owned_lobbies,
        member_lobbies=member_lobbies,
        inventory_payloads=inventory_payloads,
        transfer_players=transfer_players,
    )


@app.route('/skills')
def skills_page():
    user = require_user()
    return render_template('skills.html', user=user)


@app.route('/api/skills/tree')
def skills_tree():
    require_user()
    return jsonify(build_skill_tree_payload())


@app.route('/api/skills/state')
def skills_state():
    user = require_user()
    profile_id = parse_int(request.args.get('profile_id'), 0)
    if not profile_id:
        return jsonify({'error': 'missing_profile'}), 400
    if profile_id != user.id and not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    if not User.query.get(profile_id):
        return jsonify({'error': 'profile_not_found'}), 404
    ensure_profile_skill_state(profile_id)
    active_skill_ids = [
        row[0]
        for row in db.session.query(ProfileSkillState.skill_id)
        .filter_by(profile_id=profile_id, is_active=True)
        .all()
    ]
    return jsonify({'profile_id': profile_id, 'active_skill_ids': active_skill_ids})


@app.route('/api/skills/toggle', methods=['POST'])
def skills_toggle():
    user = require_user()
    payload = request.get_json(silent=True) or {}
    profile_id = parse_int(payload.get('profile_id'), 0)
    if not profile_id:
        return jsonify({'error': 'missing_profile'}), 400
    if profile_id != user.id and not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    if not User.query.get(profile_id):
        return jsonify({'error': 'profile_not_found'}), 404
    try:
        skill_id = parse_optional_int(payload.get('skill_id'))
    except ValueError:
        return jsonify({'error': 'invalid_skill'}), 400
    if not skill_id:
        return jsonify({'error': 'invalid_skill'}), 400
    requested_active = parse_bool(payload.get('is_active'), default=False)
    skill = SkillDefinition.query.get(skill_id)
    if not skill:
        return jsonify({'error': 'not_found'}), 404
    if not skill.is_enabled:
        return jsonify({'error': 'disabled'}), 400
    branch_skills = SkillDefinition.query.filter_by(branch_id=skill.branch_id).all()
    branch_skill_ids = [branch_skill.id for branch_skill in branch_skills]
    skills_by_level = {branch_skill.level_key: branch_skill for branch_skill in branch_skills}
    if skill.level_key not in SKILL_LEVEL_ORDER:
        return jsonify({'error': 'invalid_level'}), 400
    current_index = SKILL_LEVEL_ORDER.index(skill.level_key)
    if requested_active:
        for level_key in SKILL_LEVEL_ORDER[:current_index]:
            previous_skill = skills_by_level.get(level_key)
            if not previous_skill:
                return jsonify({'error': 'locked'}), 400
            state = ProfileSkillState.query.filter_by(
                profile_id=profile_id,
                skill_id=previous_skill.id,
            ).first()
            if not state or not state.is_active:
                return jsonify({'error': 'locked'}), 400
        state = ProfileSkillState.query.filter_by(profile_id=profile_id, skill_id=skill.id).first()
        if not state:
            state = ProfileSkillState(profile_id=profile_id, skill_id=skill.id, is_active=True)
            db.session.add(state)
        else:
            state.is_active = True
    else:
        for level_key in SKILL_LEVEL_ORDER[current_index:]:
            target_skill = skills_by_level.get(level_key)
            if not target_skill:
                continue
            state = ProfileSkillState.query.filter_by(
                profile_id=profile_id,
                skill_id=target_skill.id,
            ).first()
            if not state:
                state = ProfileSkillState(
                    profile_id=profile_id,
                    skill_id=target_skill.id,
                    is_active=False,
                )
                db.session.add(state)
            else:
                state.is_active = False
    db.session.commit()
    active_skill_ids = [
        row[0]
        for row in db.session.query(ProfileSkillState.skill_id)
        .filter(
            ProfileSkillState.profile_id == profile_id,
            ProfileSkillState.skill_id.in_(branch_skill_ids),
            ProfileSkillState.is_active.is_(True),
        )
        .all()
    ]
    if is_skill_debug_enabled():
        app.logger.info(
            'Skill toggle profile=%s skill=%s active=%s',
            profile_id,
            skill_id,
            requested_active,
        )
    return jsonify({
        'status': 'ok',
        'branch_id': skill.branch_id,
        'branch_skill_ids': branch_skill_ids,
        'active_skill_ids': active_skill_ids,
    })


@app.route('/admin/skills')
def admin_skills_page():
    user = require_user()
    if not user.is_admin:
        flash('Доступ лише для адміністратора.', 'danger')
        return redirect(url_for('index'))
    return render_template('admin_skills.html', user=user)


@app.route('/admin_skills')
def admin_skills_legacy_redirect():
    user = require_user()
    if not user.is_admin:
        flash('Доступ лише для адміністратора.', 'danger')
        return redirect(url_for('index'))
    return redirect(url_for('admin_skills_page'))


@app.route('/admin/skills/seed', methods=['POST'])
def admin_skills_seed():
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    for category_index in range(1, 6):
        category = SkillCategory.query.filter_by(sort_order=category_index).first()
        if not category:
            category = SkillCategory(name=f'Клас {category_index}', sort_order=category_index)
            db.session.add(category)
            db.session.flush()
        for subclass_index in range(1, 4):
            subclass = SkillSubclass.query.filter_by(
                category_id=category.id,
                sort_order=subclass_index,
            ).first()
            if not subclass:
                subclass = SkillSubclass(
                    category_id=category.id,
                    name=f'Підклас {subclass_index}',
                    sort_order=subclass_index,
                )
                db.session.add(subclass)
                db.session.flush()
            branch_limit = 2 if category_index == 5 and subclass_index == 1 else 3
            for branch_index in range(branch_limit):
                branch = SkillBranch.query.filter_by(
                    subclass_id=subclass.id,
                    branch_index=branch_index,
                ).first()
                if not branch:
                    branch = SkillBranch(
                        subclass_id=subclass.id,
                        name=f'Гілка {branch_index + 1}',
                        sort_order=branch_index + 1,
                        branch_index=branch_index,
                    )
                    db.session.add(branch)
                    db.session.flush()
                for level_key in SKILL_LEVEL_ORDER:
                    existing_skill = SkillDefinition.query.filter_by(
                        branch_id=branch.id,
                        level_key=level_key,
                    ).first()
                    if not existing_skill:
                        db.session.add(SkillDefinition(
                            branch_id=branch.id,
                            level_key=level_key,
                            name=f'Навичка {level_key}',
                            cost_int=None,
                            ability_type='Passive',
                            distance_type='SELF',
                            distance_int=None,
                            components=None,
                            cast_time_seconds=None,
                            duration_seconds=None,
                            description='',
                            is_enabled=True,
                        ))
    db.session.commit()
    return jsonify({'status': 'ok'})


@app.route('/admin/skills/categories', methods=['POST'])
def admin_skill_category_create():
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    payload = request.get_json(silent=True) or {}
    name = limit_text(payload.get('name'), 120)
    if not name:
        return jsonify({'error': 'invalid_name'}), 400
    next_order = db.session.query(func.max(SkillCategory.sort_order)).scalar()
    category = SkillCategory(name=name, sort_order=(next_order or 0) + 1)
    db.session.add(category)
    db.session.commit()
    return jsonify(build_skill_tree_payload()), 201


@app.route('/admin/skills/categories/<int:category_id>', methods=['PATCH'])
def admin_skill_category_update(category_id: int):
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    category = SkillCategory.query.get_or_404(category_id)
    payload = request.get_json(silent=True) or {}
    name = payload.get('name')
    if name is not None:
        name = str(name).strip()
        if not name:
            return jsonify({'error': 'invalid_name'}), 400
        category.name = name
    db.session.commit()
    return jsonify(build_skill_tree_payload())


@app.route('/admin/skills/categories/<int:category_id>', methods=['DELETE'])
def admin_skill_category_delete(category_id: int):
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    category = SkillCategory.query.get_or_404(category_id)
    db.session.delete(category)
    db.session.commit()
    return jsonify({'status': 'deleted'})


@app.route('/admin/skills/categories/<int:category_id>/move', methods=['POST'])
def admin_skill_category_move(category_id: int):
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    payload = request.get_json(silent=True) or {}
    direction = (payload.get('direction') or '').strip().lower()
    if direction not in {'up', 'down'}:
        return jsonify({'error': 'invalid_direction'}), 400
    categories = SkillCategory.query.order_by(SkillCategory.sort_order.asc(), SkillCategory.id.asc()).all()
    index_lookup = {category.id: index for index, category in enumerate(categories)}
    if category_id not in index_lookup:
        return jsonify({'error': 'not_found'}), 404
    index = index_lookup[category_id]
    swap_with = index - 1 if direction == 'up' else index + 1
    if swap_with < 0 or swap_with >= len(categories):
        return jsonify({'error': 'out_of_range'}), 400
    categories[index], categories[swap_with] = categories[swap_with], categories[index]
    for position, category in enumerate(categories, start=1):
        category.sort_order = position
    db.session.commit()
    return jsonify(build_skill_tree_payload())


@app.route('/admin/skills/subclasses', methods=['POST'])
def admin_skill_subclass_create():
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    payload = request.get_json(silent=True) or {}
    try:
        category_id = parse_optional_int(payload.get('category_id'))
    except ValueError:
        return jsonify({'error': 'invalid_category'}), 400
    if not category_id:
        return jsonify({'error': 'invalid_category'}), 400
    category = SkillCategory.query.get(category_id)
    if not category:
        return jsonify({'error': 'invalid_category'}), 400
    name = limit_text(payload.get('name'), 120)
    if not name:
        return jsonify({'error': 'invalid_name'}), 400
    next_order = (
        db.session.query(func.max(SkillSubclass.sort_order))
        .filter(SkillSubclass.category_id == category_id)
        .scalar()
    )
    subclass = SkillSubclass(
        category_id=category_id,
        name=name,
        sort_order=(next_order or 0) + 1,
    )
    db.session.add(subclass)
    db.session.commit()
    return jsonify(build_skill_tree_payload()), 201


@app.route('/admin/skills/subclasses/<int:subclass_id>', methods=['PATCH'])
def admin_skill_subclass_update(subclass_id: int):
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    subclass = SkillSubclass.query.get_or_404(subclass_id)
    payload = request.get_json(silent=True) or {}
    name = payload.get('name')
    if name is not None:
        name = str(name).strip()
        if not name:
            return jsonify({'error': 'invalid_name'}), 400
        subclass.name = name
    db.session.commit()
    return jsonify(build_skill_tree_payload())


@app.route('/admin/skills/subclasses/<int:subclass_id>', methods=['DELETE'])
def admin_skill_subclass_delete(subclass_id: int):
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    subclass = SkillSubclass.query.get_or_404(subclass_id)
    db.session.delete(subclass)
    db.session.commit()
    return jsonify({'status': 'deleted'})


@app.route('/admin/skills/subclasses/<int:subclass_id>/move', methods=['POST'])
def admin_skill_subclass_move(subclass_id: int):
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    payload = request.get_json(silent=True) or {}
    direction = (payload.get('direction') or '').strip().lower()
    if direction not in {'up', 'down'}:
        return jsonify({'error': 'invalid_direction'}), 400
    subclass = SkillSubclass.query.get_or_404(subclass_id)
    subclasses = SkillSubclass.query.filter_by(category_id=subclass.category_id).order_by(
        SkillSubclass.sort_order.asc(),
        SkillSubclass.id.asc(),
    ).all()
    index_lookup = {item.id: index for index, item in enumerate(subclasses)}
    index = index_lookup.get(subclass_id)
    if index is None:
        return jsonify({'error': 'not_found'}), 404
    swap_with = index - 1 if direction == 'up' else index + 1
    if swap_with < 0 or swap_with >= len(subclasses):
        return jsonify({'error': 'out_of_range'}), 400
    subclasses[index], subclasses[swap_with] = subclasses[swap_with], subclasses[index]
    for position, item in enumerate(subclasses, start=1):
        item.sort_order = position
    db.session.commit()
    return jsonify(build_skill_tree_payload())


@app.route('/admin/skills/branches', methods=['POST'])
def admin_skill_branch_create():
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    payload = request.get_json(silent=True) or {}
    try:
        subclass_id = parse_optional_int(payload.get('subclass_id'))
    except ValueError:
        return jsonify({'error': 'invalid_subclass'}), 400
    if not subclass_id:
        return jsonify({'error': 'invalid_subclass'}), 400
    subclass = SkillSubclass.query.get(subclass_id)
    if not subclass:
        return jsonify({'error': 'invalid_subclass'}), 400
    max_branches = max_branches_for_subclass(subclass)
    existing = SkillBranch.query.filter_by(subclass_id=subclass_id).order_by(
        SkillBranch.branch_index.asc()
    ).all()
    if len(existing) >= max_branches:
        return jsonify({'error': 'branch_limit'}), 400
    name = limit_text(payload.get('name'), 120)
    if not name:
        return jsonify({'error': 'invalid_name'}), 400
    try:
        branch_index = parse_optional_int(payload.get('branch_index'))
    except ValueError:
        return jsonify({'error': 'invalid_branch_index'}), 400
    if branch_index is None:
        used = {branch.branch_index for branch in existing}
        for candidate in range(max_branches):
            if candidate not in used:
                branch_index = candidate
                break
    if branch_index is None or branch_index < 0 or branch_index >= max_branches:
        return jsonify({'error': 'invalid_branch_index'}), 400
    if any(branch.branch_index == branch_index for branch in existing):
        return jsonify({'error': 'duplicate_branch_index'}), 400
    next_order = (
        db.session.query(func.max(SkillBranch.sort_order))
        .filter(SkillBranch.subclass_id == subclass_id)
        .scalar()
    )
    branch = SkillBranch(
        subclass_id=subclass_id,
        name=name,
        sort_order=(next_order or 0) + 1,
        branch_index=branch_index,
    )
    db.session.add(branch)
    db.session.commit()
    return jsonify(build_skill_tree_payload()), 201


@app.route('/admin/skills/branches/<int:branch_id>', methods=['PATCH'])
def admin_skill_branch_update(branch_id: int):
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    branch = SkillBranch.query.get_or_404(branch_id)
    payload = request.get_json(silent=True) or {}
    name = payload.get('name')
    if name is not None:
        name = str(name).strip()
        if not name:
            return jsonify({'error': 'invalid_name'}), 400
        branch.name = name
    if 'branch_index' in payload:
        try:
            branch_index = parse_optional_int(payload.get('branch_index'))
        except ValueError:
            return jsonify({'error': 'invalid_branch_index'}), 400
        if branch_index is None:
            return jsonify({'error': 'invalid_branch_index'}), 400
        subclass = branch.subclass
        max_branches = max_branches_for_subclass(subclass)
        if branch_index < 0 or branch_index >= max_branches:
            return jsonify({'error': 'invalid_branch_index'}), 400
        duplicate = SkillBranch.query.filter(
            SkillBranch.subclass_id == branch.subclass_id,
            SkillBranch.branch_index == branch_index,
            SkillBranch.id != branch.id,
        ).first()
        if duplicate:
            return jsonify({'error': 'duplicate_branch_index'}), 400
        branch.branch_index = branch_index
    db.session.commit()
    return jsonify(build_skill_tree_payload())


@app.route('/admin/skills/branches/<int:branch_id>', methods=['DELETE'])
def admin_skill_branch_delete(branch_id: int):
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    branch = SkillBranch.query.get_or_404(branch_id)
    db.session.delete(branch)
    db.session.commit()
    return jsonify({'status': 'deleted'})


@app.route('/admin/skills/branches/<int:branch_id>/move', methods=['POST'])
def admin_skill_branch_move(branch_id: int):
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    payload = request.get_json(silent=True) or {}
    direction = (payload.get('direction') or '').strip().lower()
    if direction not in {'up', 'down'}:
        return jsonify({'error': 'invalid_direction'}), 400
    branch = SkillBranch.query.get_or_404(branch_id)
    branches = SkillBranch.query.filter_by(subclass_id=branch.subclass_id).order_by(
        SkillBranch.sort_order.asc(),
        SkillBranch.id.asc(),
    ).all()
    index_lookup = {item.id: index for index, item in enumerate(branches)}
    index = index_lookup.get(branch_id)
    if index is None:
        return jsonify({'error': 'not_found'}), 404
    swap_with = index - 1 if direction == 'up' else index + 1
    if swap_with < 0 or swap_with >= len(branches):
        return jsonify({'error': 'out_of_range'}), 400
    branches[index], branches[swap_with] = branches[swap_with], branches[index]
    for position, item in enumerate(branches, start=1):
        item.sort_order = position
    db.session.commit()
    return jsonify(build_skill_tree_payload())


@app.route('/admin/skills/skills', methods=['POST'])
def admin_skill_definition_create():
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    payload = request.get_json(silent=True) or {}
    try:
        branch_id = parse_optional_int(payload.get('branch_id'))
    except ValueError:
        return jsonify({'error': 'invalid_branch'}), 400
    if not branch_id:
        return jsonify({'error': 'invalid_branch'}), 400
    branch = SkillBranch.query.get(branch_id)
    if not branch:
        return jsonify({'error': 'invalid_branch'}), 400
    level_key = (payload.get('level_key') or '').strip().upper()
    if level_key not in SKILL_LEVEL_ORDER:
        return jsonify({'error': 'invalid_level'}), 400
    if SkillDefinition.query.filter_by(branch_id=branch_id, level_key=level_key).first():
        return jsonify({'error': 'duplicate_level'}), 400
    name = limit_text(payload.get('name'), 120)
    if not name:
        return jsonify({'error': 'invalid_name'}), 400
    ability_type = (payload.get('ability_type') or 'Passive').strip()
    if ability_type not in {'Passive', 'Active'}:
        return jsonify({'error': 'invalid_type'}), 400
    distance_type = (payload.get('distance_type') or 'SELF').strip()
    if distance_type not in {'SELF', 'INT_METERS'}:
        return jsonify({'error': 'invalid_distance_type'}), 400
    try:
        cost_int = parse_optional_int(payload.get('cost_int'), minimum=0, maximum=GENERIC_NUMERIC_MAX)
    except ValueError:
        return jsonify({'error': 'invalid_cost'}), 400
    try:
        distance_int = parse_optional_int(payload.get('distance_int'), minimum=0, maximum=GENERIC_NUMERIC_MAX)
    except ValueError:
        return jsonify({'error': 'invalid_distance'}), 400
    try:
        cast_time_seconds = parse_optional_int(payload.get('cast_time_seconds'), minimum=0, maximum=GENERIC_NUMERIC_MAX)
    except ValueError:
        return jsonify({'error': 'invalid_cast_time'}), 400
    try:
        duration_seconds = parse_optional_int(payload.get('duration_seconds'), minimum=0, maximum=GENERIC_NUMERIC_MAX)
    except ValueError:
        return jsonify({'error': 'invalid_duration'}), 400
    components = payload.get('components')
    if components is not None:
        components = str(components).strip() or None
    description = limit_text(payload.get('description'), GENERIC_TEXT_MAX_LENGTH)
    is_enabled = parse_bool(payload.get('is_enabled'), default=True)
    skill = SkillDefinition(
        branch_id=branch_id,
        level_key=level_key,
        name=name,
        cost_int=cost_int,
        ability_type=ability_type,
        distance_type=distance_type,
        distance_int=distance_int,
        components=components,
        cast_time_seconds=cast_time_seconds,
        duration_seconds=duration_seconds,
        description=description,
        is_enabled=is_enabled,
    )
    db.session.add(skill)
    db.session.flush()
    requirements = payload.get('requirements') or []
    if isinstance(requirements, list):
        for req_value in requirements:
            req_value = str(req_value).strip()
            if req_value:
                db.session.add(SkillRequirement(skill_id=skill.id, req_type='text', req_value=req_value))
    db.session.commit()
    return jsonify(build_skill_tree_payload()), 201


@app.route('/admin/skills/skills/<int:skill_id>', methods=['PATCH'])
def admin_skill_definition_update(skill_id: int):
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    skill = SkillDefinition.query.get_or_404(skill_id)
    payload = request.get_json(silent=True) or {}
    if 'level_key' in payload:
        level_key = (payload.get('level_key') or '').strip().upper()
        if level_key not in SKILL_LEVEL_ORDER:
            return jsonify({'error': 'invalid_level'}), 400
        duplicate = SkillDefinition.query.filter(
            SkillDefinition.branch_id == skill.branch_id,
            SkillDefinition.level_key == level_key,
            SkillDefinition.id != skill.id,
        ).first()
        if duplicate:
            return jsonify({'error': 'duplicate_level'}), 400
        skill.level_key = level_key
    if 'name' in payload:
        name = limit_text(payload.get('name'), 120)
        if not name:
            return jsonify({'error': 'invalid_name'}), 400
        skill.name = name
    if 'cost_int' in payload:
        try:
            skill.cost_int = parse_optional_int(payload.get('cost_int'), minimum=0, maximum=GENERIC_NUMERIC_MAX)
        except ValueError:
            return jsonify({'error': 'invalid_cost'}), 400
    if 'ability_type' in payload:
        ability_type = (payload.get('ability_type') or '').strip()
        if ability_type not in {'Passive', 'Active'}:
            return jsonify({'error': 'invalid_type'}), 400
        skill.ability_type = ability_type
    if 'distance_type' in payload:
        distance_type = (payload.get('distance_type') or '').strip()
        if distance_type not in {'SELF', 'INT_METERS'}:
            return jsonify({'error': 'invalid_distance_type'}), 400
        skill.distance_type = distance_type
    if 'distance_int' in payload:
        try:
            skill.distance_int = parse_optional_int(payload.get('distance_int'), minimum=0, maximum=GENERIC_NUMERIC_MAX)
        except ValueError:
            return jsonify({'error': 'invalid_distance'}), 400
    if 'components' in payload:
        components = payload.get('components')
        skill.components = str(components).strip() if components not in (None, '') else None
    if 'cast_time_seconds' in payload:
        try:
            skill.cast_time_seconds = parse_optional_int(payload.get('cast_time_seconds'), minimum=0, maximum=GENERIC_NUMERIC_MAX)
        except ValueError:
            return jsonify({'error': 'invalid_cast_time'}), 400
    if 'duration_seconds' in payload:
        try:
            skill.duration_seconds = parse_optional_int(payload.get('duration_seconds'), minimum=0, maximum=GENERIC_NUMERIC_MAX)
        except ValueError:
            return jsonify({'error': 'invalid_duration'}), 400
    if 'description' in payload:
        skill.description = limit_text(payload.get('description'), GENERIC_TEXT_MAX_LENGTH)
    if 'is_enabled' in payload:
        skill.is_enabled = parse_bool(payload.get('is_enabled'), default=True)
    if 'requirements' in payload:
        SkillRequirement.query.filter_by(skill_id=skill.id).delete()
        requirements = payload.get('requirements') or []
        if isinstance(requirements, list):
            for req_value in requirements:
                req_value = str(req_value).strip()
                if req_value:
                    db.session.add(SkillRequirement(skill_id=skill.id, req_type='text', req_value=req_value))
    db.session.commit()
    return jsonify(build_skill_tree_payload())


@app.route('/admin/skills/skills/<int:skill_id>', methods=['DELETE'])
def admin_skill_definition_delete(skill_id: int):
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    skill = SkillDefinition.query.get_or_404(skill_id)
    ProfileSkillState.query.filter_by(skill_id=skill.id).delete()
    db.session.delete(skill)
    db.session.commit()
    return jsonify({'status': 'deleted'})


@app.route('/api/rules')
def rules_api_list():
    cards = RuleCard.query.order_by(RuleCard.sort_order.asc(), RuleCard.id.asc()).all()
    return jsonify([serialize_rule_card(card) for card in cards])


@app.route('/api/rules', methods=['POST'])
def rules_api_create():
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    payload = request.get_json(silent=True) or {}
    try:
        category_id = parse_optional_int(payload.get('category_id'))
    except ValueError:
        return jsonify({'error': 'invalid_category'}), 400
    title = limit_text(payload.get('title'), 120)
    short_desc = limit_text(payload.get('short_desc'), 255)
    body = limit_text(payload.get('body'), GENERIC_TEXT_MAX_LENGTH)
    style = (payload.get('style') or '').strip().lower()
    if not title or not short_desc or not body:
        return jsonify({'error': 'missing_fields'}), 400
    if style not in RULE_CARD_STYLES:
        return jsonify({'error': 'invalid_style'}), 400
    if category_id is None:
        return jsonify({'error': 'invalid_category'}), 400
    category = RuleCategory.query.get(category_id)
    if not category:
        return jsonify({'error': 'invalid_category'}), 400
    next_order = (
        db.session.query(func.max(RuleCard.sort_order))
        .filter(RuleCard.category_id == category_id)
        .scalar()
    )
    card = RuleCard(
        title=title,
        short_desc=short_desc,
        body=body,
        style=style,
        category_id=category_id,
        sort_order=(next_order or 0) + 1,
    )
    db.session.add(card)
    db.session.commit()
    return jsonify(serialize_rule_card(card)), 201


@app.route('/api/rules/<int:card_id>', methods=['PATCH'])
def rules_api_update(card_id: int):
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    card = RuleCard.query.get_or_404(card_id)
    payload = request.get_json(silent=True) or {}
    updates: dict[str, str] = {}
    if 'title' in payload:
        title = limit_text(payload.get('title'), 120)
        if not title:
            return jsonify({'error': 'invalid_title'}), 400
        updates['title'] = title
    if 'short_desc' in payload:
        short_desc = limit_text(payload.get('short_desc'), 255)
        if not short_desc:
            return jsonify({'error': 'invalid_short_desc'}), 400
        updates['short_desc'] = short_desc
    if 'body' in payload:
        body = limit_text(payload.get('body'), GENERIC_TEXT_MAX_LENGTH)
        if not body:
            return jsonify({'error': 'invalid_body'}), 400
        updates['body'] = body
    if 'style' in payload:
        style = (payload.get('style') or '').strip().lower()
        if style not in RULE_CARD_STYLES:
            return jsonify({'error': 'invalid_style'}), 400
        updates['style'] = style
    if 'category_id' in payload:
        try:
            category_id = parse_optional_int(payload.get('category_id'))
        except ValueError:
            return jsonify({'error': 'invalid_category'}), 400
        if category_id is None or not RuleCategory.query.get(category_id):
            return jsonify({'error': 'invalid_category'}), 400
        updates['category_id'] = category_id
    if not updates:
        return jsonify({'error': 'no_updates'}), 400
    previous_category_id = card.category_id
    for key, value in updates.items():
        setattr(card, key, value)
    if 'category_id' in updates and updates['category_id'] != previous_category_id:
        next_order = (
            db.session.query(func.max(RuleCard.sort_order))
            .filter(RuleCard.category_id == updates['category_id'])
            .scalar()
        )
        card.sort_order = (next_order or 0) + 1
    db.session.commit()
    if previous_category_id and previous_category_id != card.category_id:
        cards = RuleCard.query.filter_by(category_id=previous_category_id).order_by(
            RuleCard.sort_order.asc(),
            RuleCard.id.asc(),
        ).all()
        for position, item in enumerate(cards, start=1):
            item.sort_order = position
        db.session.commit()
    return jsonify(serialize_rule_card(card))


@app.route('/api/rules/<int:card_id>', methods=['DELETE'])
def rules_api_delete(card_id: int):
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    card = RuleCard.query.get_or_404(card_id)
    category_id = card.category_id
    db.session.delete(card)
    db.session.commit()
    if category_id:
        cards = RuleCard.query.filter_by(category_id=category_id).order_by(
            RuleCard.sort_order.asc(),
            RuleCard.id.asc(),
        ).all()
        for position, item in enumerate(cards, start=1):
            item.sort_order = position
        db.session.commit()
    return jsonify({'status': 'deleted'})


@app.route('/api/rules/categories')
def rules_category_list():
    categories = RuleCategory.query.order_by(RuleCategory.sort_order.asc(), RuleCategory.id.asc()).all()
    return jsonify([serialize_rule_category(category) for category in categories])


@app.route('/api/rules/categories', methods=['POST'])
def rules_category_create():
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    payload = request.get_json(silent=True) or {}
    name = limit_text(payload.get('name'), 120)
    if not name:
        return jsonify({'error': 'invalid_name'}), 400
    if RuleCategory.query.filter(func.lower(RuleCategory.name) == name.lower()).first():
        return jsonify({'error': 'duplicate'}), 400
    next_order = db.session.query(func.max(RuleCategory.sort_order)).scalar()
    category = RuleCategory(name=name, sort_order=(next_order or 0) + 1)
    db.session.add(category)
    db.session.commit()
    return jsonify(serialize_rule_category(category)), 201


@app.route('/api/rules/categories/<int:category_id>', methods=['PATCH'])
def rules_category_update(category_id: int):
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    category = RuleCategory.query.get_or_404(category_id)
    payload = request.get_json(silent=True) or {}
    name = payload.get('name')
    if name is not None:
        name = str(name).strip()
        if not name:
            return jsonify({'error': 'invalid_name'}), 400
        duplicate = RuleCategory.query.filter(
            func.lower(RuleCategory.name) == name.lower(),
            RuleCategory.id != category.id,
        ).first()
        if duplicate:
            return jsonify({'error': 'duplicate'}), 400
        category.name = name
    db.session.commit()
    return jsonify(serialize_rule_category(category))


@app.route('/api/rules/categories/<int:category_id>', methods=['DELETE'])
def rules_category_delete(category_id: int):
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    if RuleCategory.query.count() <= 1:
        return jsonify({'error': 'last_category'}), 400
    category = RuleCategory.query.get_or_404(category_id)
    db.session.delete(category)
    db.session.commit()
    return jsonify({'status': 'deleted'})


@app.route('/api/rules/categories/<int:category_id>/move', methods=['POST'])
def rules_category_move(category_id: int):
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    payload = request.get_json(silent=True) or {}
    direction = (payload.get('direction') or '').strip().lower()
    if direction not in {'up', 'down'}:
        return jsonify({'error': 'invalid_direction'}), 400
    categories = RuleCategory.query.order_by(RuleCategory.sort_order.asc(), RuleCategory.id.asc()).all()
    index_lookup = {category.id: index for index, category in enumerate(categories)}
    if category_id not in index_lookup:
        return jsonify({'error': 'not_found'}), 404
    index = index_lookup[category_id]
    swap_with = index - 1 if direction == 'up' else index + 1
    if swap_with < 0 or swap_with >= len(categories):
        return jsonify({'error': 'out_of_range'}), 400
    categories[index], categories[swap_with] = categories[swap_with], categories[index]
    for position, category in enumerate(categories, start=1):
        category.sort_order = position
    db.session.commit()
    return jsonify([serialize_rule_category(category) for category in categories])


@app.route('/api/rules/<int:card_id>/move', methods=['POST'])
def rules_card_move(card_id: int):
    user = require_user()
    if not user.is_admin:
        return jsonify({'error': 'forbidden'}), 403
    card = RuleCard.query.get_or_404(card_id)
    payload = request.get_json(silent=True) or {}
    direction = (payload.get('direction') or '').strip().lower()
    if direction not in {'up', 'down'}:
        return jsonify({'error': 'invalid_direction'}), 400
    cards = RuleCard.query.filter_by(category_id=card.category_id).order_by(
        RuleCard.sort_order.asc(),
        RuleCard.id.asc(),
    ).all()
    index_lookup = {item.id: index for index, item in enumerate(cards)}
    index = index_lookup.get(card_id)
    if index is None:
        return jsonify({'error': 'not_found'}), 404
    swap_with = index - 1 if direction == 'up' else index + 1
    if swap_with < 0 or swap_with >= len(cards):
        return jsonify({'error': 'out_of_range'}), 400
    cards[index], cards[swap_with] = cards[swap_with], cards[index]
    for position, item in enumerate(cards, start=1):
        item.sort_order = position
    db.session.commit()
    return jsonify([serialize_rule_card(item) for item in cards])


def local_item_photo(path):
    relative = normalize_user_image_path(path)
    if (not relative or not relative.startswith(('images/', 'uploads/'))
            or '..' in Path(relative).parts):
        return None
    root = Path(app.static_folder).resolve()
    try:
        file = (root / relative).resolve()
        if (file.is_relative_to(root) and file.suffix.lower() in ALLOWED_IMAGE_EXTENSIONS
                and file.is_file()):
            return send_file(file, conditional=False)
    except (OSError, ValueError, RuntimeError):
        pass
    return None


@app.get('/api/items/<int:instance_id>/photo')
def item_photo(instance_id):
    viewer = current_user()
    if not viewer:
        abort(401)
    item = ItemInstance.query.filter_by(id=instance_id).first()
    if not item or not item.definition:
        abort(404)
    lobby_id = request.args.get('lobby_id', type=int) or None
    shop = ACTIVE_SHOPS.get(lobby_id)
    in_shop = (shop and shop.owner_id == item.owner_id and shop.container_id == item.container_i
               and get_membership(viewer, lobby_id) and shop_container_definition(shop.owner_id, shop.container_id))
    if not in_shop and not can_view_inventory(viewer, item.owner_id, lobby_id):
        abort(403)
    return serve_item_photo(item.definition)


def photo_version(definition):
    return hashlib.sha256((definition.photo_key or '').encode()).hexdigest()[:12]


def serve_item_photo(definition):
    download = app.extensions.get('drive_item_photo')
    response = download(definition.photo_key or definition.id) if download else None
    if response is None:
        response = local_item_photo(definition.image_path)
    if response is None:
        if request.args.get('original') == '1':
            abort(404)
        response = redirect(url_for('static', filename='images/item-placeholder.svg'))
    response.headers.update({'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})
    return response


@app.route('/api/inventory/<int:user_id>')
def inventory_api(user_id: int):
    user = require_user()
    lobby_id = parse_int(request.args.get('lobby_id'), 0) or None
    if not lobby_id:
        membership = LobbyMember.query.filter_by(user_id=user.id).first()
        lobby_id = membership.lobby_id if membership else None
    if lobby_id and not can_view_inventory(user, user_id, lobby_id):
        return jsonify({'error': 'forbidden'}), 403
    target = User.query.get(user_id)
    if not target:
        return jsonify({'error': 'not_found'}), 404
    return jsonify(build_inventory_payload(target, lobby_id, viewer=user))


@app.route('/api/lobby/<int:lobby_id>/inventory/<int:user_id>')
def lobby_inventory_api(lobby_id: int, user_id: int):
    user = require_user()
    if not can_view_inventory(user, user_id, lobby_id):
        return jsonify({'error': 'forbidden'}), 403
    target = User.query.get(user_id)
    if not target:
        return jsonify({'error': 'not_found'}), 404
    return jsonify(build_inventory_payload(target, lobby_id, viewer=user))


@app.route('/api/lobby/<int:lobby_id>/chat', methods=['GET', 'POST'])
def lobby_chat_api(lobby_id: int):
    user = require_user()
    membership = LobbyMember.query.filter_by(lobby_id=lobby_id, user_id=user.id).first()
    if not membership:
        log_debug('Chat access denied: user %s not in lobby %s', user.id, lobby_id)
        return jsonify({'error': 'forbidden'}), 403

    if request.method == 'POST':
        data = request.get_json(silent=True) or {}
        message_text = limit_text(data.get('message'), CHAT_MESSAGE_MAX_LENGTH)
        if not message_text:
            log_debug('Chat send failed: empty message from user %s in lobby %s', user.id, lobby_id)
            return jsonify({'error': 'empty_message'}), 400
        if message_text.startswith('!'):
            roll_text = message_text[1:]
            message = create_roll_chat_message(lobby_id, user, roll_text)
        else:
            message = create_chat_message(lobby_id, user.id, message_text)
        db.session.commit()
        return jsonify({'status': 'ok', 'message': serialize_chat_message(message)})

    after_id = parse_int(request.args.get('after_id'), 0)
    query = ChatMessage.query.filter_by(lobby_id=lobby_id).order_by(ChatMessage.id.asc())
    if after_id:
        query = query.filter(ChatMessage.id > after_id)
    messages = query.limit(120).all()
    latest_id = messages[-1].id if messages else after_id
    return jsonify({
        'messages': [serialize_chat_message(message) for message in messages],
        'latest_id': latest_id,
    })


@app.route('/api/lobby/<int:lobby_id>/shop/start', methods=['POST'])
def lobby_shop_start(lobby_id: int):
    user = require_user()
    if not is_master(user, lobby_id):
        return jsonify({'error': 'forbidden'}), 403
    data = request.get_json(silent=True) or {}
    container_id = (data.get('container_id') or '').strip()
    if not container_id:
        return jsonify({'error': 'missing_container'}), 400
    membership = get_membership(user, lobby_id)
    if not membership:
        return jsonify({'error': 'forbidden'}), 403
    container_def = shop_container_definition(user.id, container_id)
    if not container_def:
        return jsonify({'error': 'invalid_container'}), 400
    ACTIVE_SHOPS[lobby_id] = ActiveShop(
        lobby_id=lobby_id,
        owner_id=user.id,
        container_id=container_id,
    )
    container_label = html.escape(container_def.get('label') or 'Магазин')
    shop_message = (
        f'Магазин відкрито: {container_label}. '
        '<span class="shop-chat-controls" data-shop-chat-controls>'
        '<button type="button" class="button ghost shop-chat-button" '
        'data-shop-chat-action="open">Увійти в магазин</button>'
        '<button type="button" class="button ghost shop-chat-button" '
        'data-shop-chat-action="close" data-shop-master-only="true">❌</button>'
        '</span>'
    )
    create_chat_message(lobby_id, user.id, shop_message, is_system=True)
    db.session.commit()
    log_shop_debug('Shop started lobby=%s owner=%s container=%s', lobby_id, user.id, container_id)
    return jsonify({'ok': True})


@app.route('/api/lobby/<int:lobby_id>/shop/stop', methods=['POST'])
def lobby_shop_stop(lobby_id: int):
    user = require_user()
    if not is_master(user, lobby_id):
        return jsonify({'error': 'forbidden'}), 403
    membership = get_membership(user, lobby_id)
    if not membership:
        return jsonify({'error': 'forbidden'}), 403
    if ACTIVE_SHOPS.pop(lobby_id, None):
        create_chat_message(lobby_id, user.id, 'Магазин закрито.', is_system=True)
        db.session.commit()
        log_shop_debug('Shop stopped lobby=%s user=%s', lobby_id, user.id)
    return jsonify({'ok': True})


@app.route('/api/lobby/<int:lobby_id>/shop/status')
def lobby_shop_status(lobby_id: int):
    user = require_user()
    membership = get_membership(user, lobby_id)
    if not membership:
        return jsonify({'error': 'forbidden'}), 403
    shop = ACTIVE_SHOPS.get(lobby_id)
    if not shop:
        return jsonify({'active': False})
    container_def = shop_container_definition(shop.owner_id, shop.container_id)
    if not container_def:
        ACTIVE_SHOPS.pop(lobby_id, None)
        log_shop_debug('Shop reset lobby=%s invalid container', lobby_id)
        return jsonify({'active': False})
    instances = ItemInstance.query.filter_by(
        owner_id=shop.owner_id,
        container_i=shop.container_id,
    ).all()
    items_payload = [build_instance_payload(instance, user, lobby_id) for instance in instances if instance.definition]
    return jsonify({
        'active': True,
        'container_id': shop.container_id,
        'container': container_def,
        'items': items_payload,
    })


@app.route('/api/lobby/<int:lobby_id>/skill-check/start', methods=['POST'])
def start_skill_check(lobby_id: int):
    user = require_user()
    if not is_lobby_master(user, lobby_id):
        return jsonify({'error': 'forbidden'}), 403

    lobby = Lobby.query.get(lobby_id)
    if not lobby:
        return jsonify({'error': 'not_found'}), 404

    data = request.get_json(silent=True) or {}
    target_user_id = parse_int(str(data.get('target_user_id') or ''), 0)
    difficulty = parse_int(str(data.get('difficulty') or ''), 0)
    if difficulty < 5 or difficulty > 30:
        return jsonify({'error': 'invalid_difficulty'}), 400

    target_member = LobbyMember.query.filter_by(lobby_id=lobby_id, user_id=target_user_id).first()
    if not target_member:
        return jsonify({'error': 'invalid_target'}), 400

    existing = ACTIVE_SKILL_CHECKS.get(lobby_id)
    if existing and existing.status != 'completed':
        return jsonify({'error': 'already_active'}), 409

    now = datetime.utcnow()
    check = ActiveSkillCheck(
        id=secrets.token_hex(8),
        lobby_id=lobby_id,
        target_user_id=target_user_id,
        difficulty=difficulty,
        required_successes=skill_check_required_successes(difficulty),
        max_failures=skill_check_max_failures(difficulty),
        pending_until=now + timedelta(seconds=SKILL_CHECK_PENDING_LIMIT),
    )
    ACTIVE_SKILL_CHECKS[lobby_id] = check
    return jsonify({'status': 'ok', 'check': serialize_skill_check(check)})


@app.route('/api/lobby/<int:lobby_id>/skill-check/status')
def skill_check_status(lobby_id: int):
    user = require_user()
    membership = LobbyMember.query.filter_by(lobby_id=lobby_id, user_id=user.id).first()
    if not membership:
        return jsonify({'error': 'forbidden'}), 403

    check = ACTIVE_SKILL_CHECKS.get(lobby_id)
    if not check:
        return jsonify({'check': None})

    if skill_check_expired(check):
        complete_skill_check(check, success=False, reason='timeout')
        return jsonify({'check': None})

    return jsonify({'check': serialize_skill_check(check)})


@app.route('/api/lobby/<int:lobby_id>/skill-check/accept', methods=['POST'])
def accept_skill_check(lobby_id: int):
    user = require_user()
    membership = LobbyMember.query.filter_by(lobby_id=lobby_id, user_id=user.id).first()
    if not membership:
        return jsonify({'error': 'forbidden'}), 403

    check = ACTIVE_SKILL_CHECKS.get(lobby_id)
    if not check:
        return jsonify({'error': 'not_found'}), 404
    if check.target_user_id != user.id:
        return jsonify({'error': 'forbidden'}), 403
    if check.status != 'pending':
        return jsonify({'error': 'already_started'}), 409
    if skill_check_expired(check):
        complete_skill_check(check, success=False, reason='timeout')
        return jsonify({'error': 'expired'}), 409

    now = datetime.utcnow()
    check.status = 'active'
    check.started_at = now
    check.expires_at = now + timedelta(seconds=SKILL_CHECK_TIME_LIMIT)
    check.successes = 0
    check.failures = 0

    return jsonify({'status': 'ok', 'check': serialize_skill_check(check)})


@app.route('/api/lobby/<int:lobby_id>/skill-check/result', methods=['POST'])
def skill_check_result(lobby_id: int):
    user = require_user()
    membership = LobbyMember.query.filter_by(lobby_id=lobby_id, user_id=user.id).first()
    if not membership:
        return jsonify({'error': 'forbidden'}), 403

    check = ACTIVE_SKILL_CHECKS.get(lobby_id)
    if not check:
        return jsonify({'error': 'not_found'}), 404
    if check.target_user_id != user.id:
        return jsonify({'error': 'forbidden'}), 403
    if check.status != 'active':
        return jsonify({'error': 'not_active'}), 409
    if skill_check_expired(check):
        complete_skill_check(check, success=False, reason='timeout')
        return jsonify({'error': 'expired'}), 409

    data = request.get_json(silent=True) or {}
    hit = data.get('hit')
    if not isinstance(hit, bool):
        return jsonify({'error': 'invalid_result'}), 400

    if hit:
        check.successes += 1
        if check.successes >= check.required_successes:
            complete_skill_check(check, success=True)
            return jsonify({'status': 'completed', 'result': 'success'})
    else:
        check.failures += 1
        if check.failures >= check.max_failures:
            complete_skill_check(check, success=False, reason='max_failures')
            return jsonify({'status': 'completed', 'result': 'failure'})

    return jsonify({'status': 'ok', 'check': serialize_skill_check(check)})



def _assert_version(instance: ItemInstance, version: int) -> bool:
    if instance.version != version:
        if inventory_logger.handlers:
            inventory_logger.error(
                'Inventory lock conflict for item %s: expected=%s actual=%s',
                instance.id,
                version,
                instance.version,
            )
        return False
    return True


def _require_version(version: int) -> bool:
    return version > 0


def rotation_allowed(container_id: str) -> bool:
    return container_size(container_id) is not None


def current_lobby_id_for(user: User) -> Optional[int]:
    membership = LobbyMember.query.filter_by(user_id=user.id).first()
    return membership.lobby_id if membership else None


def master_user_id(lobby_id: Optional[int]) -> Optional[int]:
    if not lobby_id:
        return None
    lobby = Lobby.query.get(lobby_id)
    if not lobby:
        return None
    return lobby.admin_id


def auto_place_item(
    instance: ItemInstance,
    container_id: str,
    *,
    prefer_rotation: Optional[int] = None,
) -> Optional[tuple[int, int, int]]:
    rotations = [normalize_rotation_value(prefer_rotation)]
    rotations.append(1 - rotations[0])
    for rotation in rotations:
        position = find_first_fit(instance, container_id, rotation)
        if position:
            return position[0], position[1], rotation
    return None


def preferred_container_ids(owner_id: int) -> list[str]:
    containers: list[str] = []
    seen: set[str] = set()
    instances = ItemInstance.query.filter_by(owner_id=owner_id).all()
    bag_instances = []
    fast_instances = []
    for instance in instances:
        definition = instance.definition
        if definition is None:
            continue
        if (
            instance.container_i in EQUIPMENT_GRIDS
            and definition.is_cloth
            and (definition.bag_width or 0) > 0
            and (definition.bag_height or 0) > 0
        ):
            bag_instances.append(instance)
        if (
            instance.container_i == 'equip_belt'
            and definition.item_type
            and definition.item_type.name == 'belt'
            and (definition.fast_w or 0) > 0
            and (definition.fast_h or 0) > 0
        ):
            fast_instances.append(instance)

    for bag_instance in bag_instances:
        container_id = f'bag:{bag_instance.id}'
        if container_id not in seen:
            containers.append(container_id)
            seen.add(container_id)

    for fast_instance in fast_instances:
        container_id = f'fast:{fast_instance.id}'
        if container_id not in seen:
            containers.append(container_id)
            seen.add(container_id)
    for container_id in list(EQUIPMENT_GRIDS.keys()) + list(SPECIAL_GRIDS.keys()):
        if container_id not in seen:
            containers.append(container_id)
            seen.add(container_id)

    containers.append('hands')
    return containers


def find_preferred_placement(
    instance: ItemInstance,
    owner_id: int,
    *,
    prefer_container: Optional[str] = None,
) -> Optional[tuple[str, int, int, int]]:
    candidate_containers: list[str] = []
    seen: set[str] = set()
    if prefer_container:
        candidate_containers.append(prefer_container)
        seen.add(prefer_container)
    for container_id in preferred_container_ids(owner_id):
        if container_id in seen:
            continue
        candidate_containers.append(container_id)
        seen.add(container_id)

    for container_id in candidate_containers:
        if not container_size(container_id):
            continue
        allowed, _reason = is_container_allowed(instance, container_id, owner_id)
        if not allowed:
            continue
        target_pos = auto_place_item(instance, container_id)
        if target_pos:
            return container_id, target_pos[0], target_pos[1], target_pos[2]
    return None


def repack_instances_for_definition(definition: ItemDefinition) -> list[int]:
    instances = (
        ItemInstance.query
        .filter_by(template_id=definition.id)
        .order_by(ItemInstance.owner_id.asc(), ItemInstance.id.asc())
        .all()
    )
    if not instances:
        return []
    invalid_instances: list[ItemInstance] = []
    for instance in instances:
        container_id = instance.container_i or 'hands'
        rotation = normalize_rotation_value(instance.rotated)
        if not container_size(container_id):
            invalid_instances.append(instance)
            continue
        allowed, _reason = is_container_allowed(instance, container_id, instance.owner_id)
        if not allowed:
            invalid_instances.append(instance)
            continue
        if instance.pos_x is None or instance.pos_y is None:
            invalid_instances.append(instance)
            continue
        valid, _reason = can_place_item(instance, container_id, instance.pos_x, instance.pos_y, rotation)
        if not valid:
            invalid_instances.append(instance)
            continue

    for instance in invalid_instances:
        instance.pos_x = None
        instance.pos_y = None
    db.session.flush()

    unplaced_ids: list[int] = []
    for instance in invalid_instances:
        placement = find_preferred_placement(
            instance,
            instance.owner_id,
            prefer_container=instance.container_i,
        )
        if placement:
            container_id, pos_x, pos_y, rotation = placement
            instance.container_i = container_id
            instance.pos_x = pos_x
            instance.pos_y = pos_y
            instance.rotated = rotation
        else:
            instance.pos_x = None
            instance.pos_y = None
            unplaced_ids.append(instance.id)
        instance.version += 1
    return unplaced_ids


def log_weight_breakdown(instances: list[ItemInstance], reason: str) -> None:
    if not inventory_logger.handlers:
        return
    inventory_logger.error('Weight calculation warning: %s', reason)
    for instance in instances:
        definition = instance.definition
        amount = max(instance.amount or 0, 0)
        inventory_logger.error(
            'Weight item %s template=%s amount=%s weight=%s',
            instance.id,
            definition.id,
            amount,
            definition.weight,
        )


def resolve_durability_value(
    definition: ItemDefinition,
    requested_value: Optional[int],
    *,
    randomize: bool = False,
) -> Optional[int]:
    if not has_durability(definition):
        return None
    max_durability = max(definition.max_durability or 1, 1)
    if randomize:
        return random.randint(0, max_durability)
    if requested_value is None:
        return max_durability
    return min(max(requested_value, 0), max_durability)


@app.route('/api/debug/db')
def debug_db():
    require_user()
    db_path = active_database_path()
    return jsonify({
        'ok': True,
        'uri': app.config.get('SQLALCHEMY_DATABASE_URI'),
        'path': db_path,
        'exists': os.path.exists(db_path),
    })


@app.route('/api/inventory/move', methods=['POST'])
def move_inventory_item():
    user = require_user()
    data = request.get_json(silent=True) or {}
    item_id = parse_int(data.get('item_id'), 0)
    container_id = (data.get('container_id') or '').strip()
    pos_x = data.get('pos_x')
    pos_y = data.get('pos_y')
    rotated = data.get('rotated')
    version = parse_int(data.get('version'), 0)

    instance = ItemInstance.query.get(item_id)
    if not instance:
        return jsonify({'ok': False, 'error': 'not_found'}), 404
    lobby_id = current_lobby_id_for(user)
    if not can_edit_inventory(user, instance.owner_id, lobby_id):
        return jsonify({'ok': False, 'error': 'forbidden'}), 403
    if not _require_version(version):
        return jsonify({'ok': False, 'error': 'missing_version'}), 400
    if not _assert_version(instance, version):
        return jsonify({'ok': False, 'error': 'conflict'}), 409
    if not container_id:
        return jsonify({'error': 'missing_container'}), 400

    allowed, reason = is_container_allowed(instance, container_id, instance.owner_id)
    if not allowed:
        if inventory_logger.handlers:
            inventory_logger.error('Inventory move rejected: %s', reason)
        return jsonify({'error': reason}), 400

    if instance.container_i in EQUIPMENT_GRIDS and container_id not in EQUIPMENT_GRIDS:
        if instance.definition.is_cloth and instance.definition.bag_width and instance.definition.bag_height:
            bag_id = f'bag:{instance.id}'
            bag_items = ItemInstance.query.filter_by(
                owner_id=instance.owner_id,
                container_i=bag_id,
            ).count()
            if bag_items:
                if inventory_logger.handlers:
                    inventory_logger.error('Cannot unequip cloth bag %s with items inside', instance.id)
                return jsonify({'error': 'backpack_not_empty'}), 400
    if instance.container_i == 'equip_belt' and container_id != 'equip_belt':
        fast_container_id = f'fast:{instance.id}'
        fast_items = ItemInstance.query.filter_by(
            owner_id=instance.owner_id,
            container_i=fast_container_id,
        ).count()
        if fast_items:
            if inventory_logger.handlers:
                inventory_logger.error('Cannot unequip belt %s with items in fast slots', instance.id)
            return jsonify({'error': 'belt_not_empty'}), 400

    rotation_value = normalize_rotation(instance.definition, rotated)
    if rotation_value and not rotation_allowed(container_id):
        if inventory_logger.handlers:
            inventory_logger.error('Rotation not allowed in container %s', container_id)
        return jsonify({'error': 'rotation_not_allowed'}), 400
    target_pos_x = parse_int(pos_x, 0, minimum=0) if pos_x is not None else None
    target_pos_y = parse_int(pos_y, 0, minimum=0) if pos_y is not None else None
    if target_pos_x is not None and target_pos_x < 1:
        return jsonify({'error': 'out_of_bounds'}), 400
    if target_pos_y is not None and target_pos_y < 1:
        return jsonify({'error': 'out_of_bounds'}), 400
    if target_pos_x is not None and target_pos_y is not None:
        valid, reason = can_place_item(instance, container_id, target_pos_x, target_pos_y, rotation_value)
        if not valid:
            if inventory_logger.handlers:
                inventory_logger.error('Inventory move rejected: %s', reason)
            return jsonify({'error': reason}), 400
    if target_pos_x is None or target_pos_y is None:
        auto_pos = find_first_fit(instance, container_id, rotation_value)
        if not auto_pos:
            if inventory_logger.handlers:
                inventory_logger.error('No space to auto-place item %s in %s', instance.id, container_id)
            return jsonify({'error': 'no_space'}), 400
        target_pos_x, target_pos_y = auto_pos

    instance.container_i = container_id
    instance.pos_x = target_pos_x
    instance.pos_y = target_pos_y
    instance.rotated = rotation_value
    instance.version += 1
    db.session.commit()
    return jsonify({'status': 'ok'})


@app.route('/api/inventory/rotate', methods=['POST'])
def rotate_inventory_item():
    user = require_user()
    data = request.get_json(silent=True) or {}
    item_id = parse_int(data.get('item_id'), 0)
    version = parse_int(data.get('version'), 0)

    instance = ItemInstance.query.get(item_id)
    if not instance:
        return jsonify({'ok': False, 'error': 'not_found'}), 404
    lobby_id = current_lobby_id_for(user)
    if not can_edit_inventory(user, instance.owner_id, lobby_id):
        return jsonify({'ok': False, 'error': 'forbidden'}), 403
    if not _require_version(version):
        return jsonify({'ok': False, 'error': 'missing_version'}), 400
    if not _assert_version(instance, version):
        return jsonify({'ok': False, 'error': 'conflict'}), 409
    if not rotation_allowed(instance.container_i):
        return jsonify({'error': 'rotation_not_allowed'}), 400
    if instance.pos_x is None or instance.pos_y is None:
        return jsonify({'error': 'invalid_position'}), 400

    new_rotation = 1 if normalize_rotation_value(instance.rotated) == 0 else 0
    valid, reason = can_place_item(instance, instance.container_i, instance.pos_x, instance.pos_y, new_rotation)
    if not valid:
        if inventory_logger.handlers:
            inventory_logger.error('Rotation failed for item %s: %s', instance.id, reason)
        return jsonify({'error': 'invalid_rotation'}), 400
    instance.rotated = new_rotation
    instance.version += 1
    db.session.commit()
    return jsonify({
        'ok': True,
        'instance': build_instance_payload(instance, user, lobby_id),
        'weight': build_weight_payload(instance.owner_id, log_context='rotate'),
    })


@app.route('/api/inventory/split', methods=['POST'])
def split_inventory_item():
    user = require_user()
    data = request.get_json(silent=True) or {}
    item_id = parse_int(data.get('item_id'), 0)
    version = parse_int(data.get('version'), 0)
    amount = parse_int(data.get('amount'), 0)
    split_half = str(data.get('split_half') or '').lower() in {'1', 'true', 'yes'}
    if inventory_logger.handlers:
        inventory_logger.info(
            'Split request user=%s item_id=%s version=%s split_half=%s amount=%s',
            user.id,
            item_id,
            version,
            split_half,
            amount,
        )

    instance = ItemInstance.query.get(item_id)
    if not instance:
        return jsonify({'ok': False, 'error': 'not_found'}), 404
    lobby_id = current_lobby_id_for(user)
    if not can_edit_inventory(user, instance.owner_id, lobby_id):
        return jsonify({'ok': False, 'error': 'forbidden'}), 403
    if not _require_version(version):
        return jsonify({'ok': False, 'error': 'missing_version'}), 400
    if not stackable_type(instance.definition) or has_durability(instance.definition):
        return jsonify({'ok': False, 'error': 'not_stackable'}), 400

    class SplitError(Exception):
        def __init__(self, reason: str, status: int = 400):
            super().__init__(reason)
            self.reason = reason
            self.status = status

    before_amount = instance.amount
    split_amount = 0
    target_pos = None
    new_instance = None
    try:
        db.session.refresh(instance)
        if instance.version != version:
            raise SplitError('conflict', 409)
        current_amount = instance.amount
        split_amount = current_amount // 2 if split_half else amount
        if inventory_logger.handlers:
            inventory_logger.info(
                'Split decision item_id=%s current_amount=%s split_amount=%s',
                instance.id,
                current_amount,
                split_amount,
            )
        if split_amount <= 0 or split_amount >= current_amount:
            raise SplitError('invalid_amount')
        max_amount = normalized_max_amount(instance.definition)
        if split_amount > max_amount or (current_amount - split_amount) > max_amount:
            raise SplitError('max_stack_exceeded')
        temp_instance = PlacementPreview(
            owner_id=instance.owner_id,
            definition=instance.definition,
            id=0,
        )
        target_pos = find_first_fit(
            temp_instance,
            instance.container_i,
            normalize_rotation_value(instance.rotated),
        )
        if not target_pos:
            raise SplitError('no_space')

        instance.amount = current_amount - split_amount
        instance.version += 1
        new_instance = ItemInstance(
            owner_id=instance.owner_id,
            template_id=instance.template_id,
            container_i=instance.container_i,
            pos_x=target_pos[0],
            pos_y=target_pos[1],
            rotated=normalize_rotation_value(instance.rotated),
            str_current=instance.str_current,
            amount=split_amount,
            custom_name=instance.custom_name,
            custom_description=instance.custom_description,
            version=1,
        )
        db.session.add(new_instance)
        db.session.flush()
        db.session.commit()
    except SplitError as exc:
        db.session.rollback()
        if inventory_logger.handlers:
            inventory_logger.info('Split rejected item_id=%s reason=%s', item_id, exc.reason)
        return jsonify({'ok': False, 'error': exc.reason}), exc.status
    except SQLAlchemyError as exc:
        db.session.rollback()
        if inventory_logger.handlers:
            inventory_logger.error('Split failed due to database error: %s', exc)
        return jsonify({'ok': False, 'error': 'server_error'}), 500

    if inventory_logger.handlers:
        inventory_logger.info(
            'Split applied item_id=%s before_amount=%s split_amount=%s after_amount=%s new_instance_id=%s container_id=%s pos=%s',
            instance.id,
            before_amount,
            split_amount,
            instance.amount,
            new_instance.id,
            instance.container_i,
            target_pos,
        )
    return jsonify({
        'ok': True,
        'instances': [
            build_instance_payload(instance, user, lobby_id),
            build_instance_payload(new_instance, user, lobby_id),
        ],
        'new_instance_id': new_instance.id,
    })


@app.route('/api/inventory/merge', methods=['POST'])
def merge_inventory_items():
    user = require_user()
    data = request.get_json(silent=True) or {}
    source_id = parse_int(data.get('source_instance_id'), 0)
    target_id = parse_int(data.get('target_instance_id'), 0)
    source_version = parse_int(data.get('source_version'), 0)
    target_version = parse_int(data.get('target_version'), 0)

    source = ItemInstance.query.get(source_id)
    target = ItemInstance.query.get(target_id)
    if not source or not target:
        return jsonify({'ok': False, 'error': 'not_found'}), 404
    lobby_id = current_lobby_id_for(user)
    if not can_edit_inventory(user, source.owner_id, lobby_id):
        return jsonify({'ok': False, 'error': 'forbidden'}), 403
    if not can_edit_inventory(user, target.owner_id, lobby_id):
        return jsonify({'ok': False, 'error': 'forbidden'}), 403
    if not _require_version(source_version) or not _require_version(target_version):
        return jsonify({'ok': False, 'error': 'missing_version'}), 400
    if not _assert_version(source, source_version) or not _assert_version(target, target_version):
        return jsonify({'ok': False, 'error': 'conflict'}), 409
    if not is_master(user, lobby_id) and source.owner_id != target.owner_id:
        return jsonify({'ok': False, 'error': 'forbidden'}), 403
    if source.template_id != target.template_id:
        return jsonify({'ok': False, 'error': 'template_mismatch'}), 400
    if not stackable_type(source.definition):
        return jsonify({'ok': False, 'error': 'not_stackable'}), 400
    max_amount = normalized_max_amount(source.definition)
    total_amount = source.amount + target.amount

    if source.amount > target.amount:
        target.custom_name = source.custom_name

    updated_instances = []
    deleted_instance_id = None
    if total_amount <= max_amount:
        target.amount = normalize_stack_amount(target.definition, total_amount)
        target.version += 1
        updated_instances.append(target)
        deleted_instance_id = source.id
        db.session.delete(source)
    else:
        target.amount = max_amount
        target.version += 1
        source.amount = total_amount - max_amount
        source.version += 1
        updated_instances.extend([target, source])
    db.session.commit()
    return jsonify({
        'ok': True,
        'instances': [build_instance_payload(instance, user, lobby_id) for instance in updated_instances],
        'deleted_instance_id': deleted_instance_id,
        'weight': build_weight_payload(target.owner_id, log_context='merge'),
    })


@app.route('/api/inventory/use', methods=['POST'])
def use_inventory_item():
    user = require_user()
    data = request.get_json(silent=True) or {}
    item_id = parse_int(data.get('item_id'), 0)
    version = parse_int(data.get('version'), 0)

    instance = ItemInstance.query.get(item_id)
    if not instance:
        return jsonify({'ok': False, 'error': 'not_found'}), 404
    lobby_id = current_lobby_id_for(user)
    if not can_edit_inventory(user, instance.owner_id, lobby_id):
        log_debug('Use failed: user %s cannot use item %s', user.id, item_id)
        return jsonify({'ok': False, 'error': 'forbidden'}), 403
    if not _require_version(version):
        log_debug('Use failed: missing version for item %s', item_id)
        return jsonify({'ok': False, 'error': 'missing_version'}), 400
    if not _assert_version(instance, version):
        return jsonify({'ok': False, 'error': 'conflict'}), 409

    item_type = instance.definition.item_type.name
    if item_type not in {'food', 'map', 'weapon'}:
        log_debug('Use rejected for item %s: invalid type %s', instance.id, item_type)
        return jsonify({'ok': False, 'error': 'not_usable'}), 400

    if item_type == 'food':
        if lobby_id:
            create_chat_message(lobby_id, user.id, f'{user.nickname} used {item_display_name(instance)}', is_system=True)
        db.session.delete(instance)
        db.session.commit()
        return jsonify({
            'ok': True,
            'deleted_instance_id': instance.id,
            'weight': build_weight_payload(user.id, log_context='use_food'),
        })

    if item_type == 'weapon':
        class UseError(Exception):
            def __init__(self, reason: str, status: int = 400):
                super().__init__(reason)
                self.reason = reason
                self.status = status

        try:
            db.session.refresh(instance)
            if instance.version != version:
                raise UseError('conflict', 409)
            if not has_durability(instance.definition):
                log_debug('Use rejected for item %s: missing durability', instance.id)
                raise UseError('broken_weapon')
            log_weapon_ammo_step(
                lobby_id,
                user.id,
                'Weapon selected: %s',
                item_display_name(instance),
            )
            max_durability = max(instance.definition.max_durability or 0, 0)
            current_durability = instance.str_current if instance.str_current is not None else max_durability
            if current_durability <= 0:
                log_weapon_ammo_step(lobby_id, user.id, 'Use blocked: broken weapon.')
                raise UseError('broken_weapon')

            weapon_ammo = normalize_ammo_type(instance.definition.ammo_type)
            ammo_label = (instance.definition.ammo_type or '').strip()
            consumed_ammo = None
            if weapon_ammo:
                ammo_instances = (
                    ItemInstance.query
                    .join(ItemDefinition, ItemInstance.template_id == ItemDefinition.id)
                    .join(ItemType, ItemDefinition.type_id == ItemType.id)
                    .filter(ItemInstance.owner_id == instance.owner_id)
                    .filter(ItemType.name == 'ammo')
                    .all()
                )
                matching = [
                    ammo_instance
                    for ammo_instance in ammo_instances
                    if normalize_ammo_type(ammo_instance.definition.ammo_type) == weapon_ammo
                ]
                matching.sort(key=lambda ammo_instance: (
                    0 if ammo_instance.container_i.startswith('fast:') else 1,
                    ammo_instance.amount or 0,
                    ammo_instance.id,
                ))
                log_weapon_ammo_step(
                    lobby_id,
                    user.id,
                    'Ammo search: %s',
                    'found' if matching else 'none',
                )
                if not matching:
                    log_weapon_ammo_step(lobby_id, user.id, 'Use blocked: no ammo.')
                    raise UseError('no_ammo')
                consumed_ammo = matching[0]
                if consumed_ammo.amount > 1:
                    consumed_ammo.amount = max(consumed_ammo.amount - 1, 0)
                    consumed_ammo.version += 1
                else:
                    db.session.delete(consumed_ammo)
                log_weapon_ammo_step(
                    lobby_id,
                    user.id,
                    'Ammo consumed: %s (id=%s)',
                    consumed_ammo.definition.name,
                    consumed_ammo.id,
                )

            roll = random.randint(0, 3)
            instance.str_current = max(current_durability - roll, 0)
            instance.version += 1
            log_weapon_ammo_step(
                lobby_id,
                user.id,
                'Durability reduced: -%s (now %s).',
                roll,
                instance.str_current,
            )
            if lobby_id:
                durability_part = f'-{roll} durability'
                if weapon_ammo:
                    message = (
                        f'{user.nickname} used {item_display_name(instance)} '
                        f'(-1 {ammo_label or instance.definition.ammo_type}, {durability_part})'
                    )
                else:
                    message = f'{user.nickname} used {item_display_name(instance)} ({durability_part})'
                create_chat_message(lobby_id, user.id, message, is_system=True)
            log_weapon_ammo_step(lobby_id, user.id, 'Use success.')
            db.session.commit()
        except UseError as exc:
            db.session.rollback()
            log_weapon_ammo_step(lobby_id, user.id, 'Use failed: %s.', exc.reason)
            if lobby_id:
                if exc.reason == 'no_ammo':
                    ammo_label = (instance.definition.ammo_type or '').strip()
                    create_chat_message(
                        lobby_id,
                        user.id,
                        f'{user.nickname} tried to use {item_display_name(instance)} but has no {ammo_label}.',
                        is_system=True,
                    )
                elif exc.reason == 'broken_weapon':
                    create_chat_message(
                        lobby_id,
                        user.id,
                        f'{user.nickname} tried to use {item_display_name(instance)} but it is broken.',
                        is_system=True,
                    )
            return jsonify({'ok': False, 'error': exc.reason}), exc.status
        except SQLAlchemyError:
            db.session.rollback()
            log_weapon_ammo_step(lobby_id, user.id, 'Use failed: db_error.')
            return jsonify({'ok': False, 'error': 'db_error'}), 500

        return jsonify({
            'ok': True,
            'instance': build_instance_payload(instance, user, lobby_id),
            'weight': build_weight_payload(user.id, log_context='use_weapon'),
        })

    if lobby_id:
        create_chat_message(lobby_id, user.id, f'{user.nickname} used {item_display_name(instance)}', is_system=True)
    return jsonify({
        'ok': True,
        'map_image': None,
        'weight': build_weight_payload(user.id, log_context='use_map'),
    })


@app.route('/api/inventory/durability', methods=['POST'])
def update_inventory_durability():
    user = require_user()
    data = request.get_json(silent=True) or {}
    item_id = parse_int(data.get('item_id'), 0)
    version = parse_int(data.get('version'), 0)
    value = parse_int(data.get('value'), 0)

    instance = ItemInstance.query.get(item_id)
    if not instance:
        return jsonify({'ok': False, 'error': 'not_found'}), 404
    lobby_id = current_lobby_id_for(user)
    if not is_master(user, lobby_id):
        return jsonify({'ok': False, 'error': 'forbidden'}), 403
    if not _require_version(version):
        return jsonify({'ok': False, 'error': 'missing_version'}), 400
    if not _assert_version(instance, version):
        return jsonify({'ok': False, 'error': 'conflict'}), 409
    if not has_durability(instance.definition) or stackable_type(instance.definition):
        if inventory_logger.handlers:
            inventory_logger.error('Durability update rejected for item %s', instance.id)
        return jsonify({'ok': False, 'error': 'invalid_item'}), 400
    max_durability = max(instance.definition.max_durability or 0, 0)
    if value < 0 or value > max_durability:
        if inventory_logger.handlers:
            inventory_logger.error('Durability update rejected for item %s: out of range', instance.id)
        return jsonify({'ok': False, 'error': 'invalid_value'}), 400
    instance.str_current = value
    instance.version += 1
    db.session.commit()
    return jsonify({
        'ok': True,
        'instance': build_instance_payload(instance, user, lobby_id),
        'weight': build_weight_payload(instance.owner_id, log_context='durability'),
    })


@app.route('/api/master/item_instance/set_durability', methods=['POST'])
def set_master_durability():
    user = require_user()
    data = request.get_json(silent=True) or {}
    item_id = parse_int(data.get('item_id'), 0)
    version = parse_int(data.get('version'), 0)
    value = parse_int(data.get('value'), 0)

    instance = ItemInstance.query.get(item_id)
    if not instance:
        return jsonify({'ok': False, 'error': 'not_found'}), 404
    lobby_id = current_lobby_id_for(user)
    if not is_master(user, lobby_id):
        return jsonify({'ok': False, 'error': 'forbidden'}), 403
    if not _require_version(version):
        return jsonify({'ok': False, 'error': 'missing_version'}), 400
    if not _assert_version(instance, version):
        return jsonify({'ok': False, 'error': 'conflict'}), 409
    if not has_durability(instance.definition):
        if inventory_logger.handlers:
            inventory_logger.error('Durability update rejected for item %s', instance.id)
        return jsonify({'ok': False, 'error': 'invalid_item'}), 400
    max_durability = max(instance.definition.max_durability or 0, 0)
    value = min(max(value, 0), max_durability)
    instance.str_current = value
    instance.version += 1
    db.session.commit()
    return jsonify({
        'ok': True,
        'instance': build_instance_payload(instance, user, lobby_id),
        'weight': build_weight_payload(instance.owner_id, log_context='master_durability'),
    })


@app.route('/api/master/character_stats/update', methods=['POST'])
def update_character_stats():
    user = require_user()
    data = request.get_json(silent=True) or {}
    lobby_id = parse_int(data.get('lobby_id'), 0)
    if not is_master(user, lobby_id):
        return jsonify({'error': 'forbidden'}), 403
    target_user_id = parse_int(data.get('user_id'), 0)
    if not target_user_id:
        return jsonify({'error': 'invalid_user'}), 400
    target_membership = LobbyMember.query.filter_by(
        lobby_id=lobby_id,
        user_id=target_user_id,
    ).first()
    if not target_membership:
        return jsonify({'error': 'not_in_lobby'}), 403
    target_user = User.query.get(target_user_id)
    if not target_user:
        return jsonify({'error': 'not_found'}), 404
    stats = ensure_character_stats(target_user_id)
    hp_max, mana_max = compute_max_stats(stats.strength or 10)
    stats.hp_max = hp_max
    stats.mana_max = mana_max
    hp_current = parse_int(data.get('hp_current'), stats.hp_current or hp_max, minimum=0, maximum=GENERIC_NUMERIC_MAX)
    mana_current = parse_int(data.get('mana_current'), stats.mana_current or mana_max, minimum=0, maximum=GENERIC_NUMERIC_MAX)
    attributes = ensure_character_attributes(target_user_id)
    derived_stats = compute_character_derived_stats(target_user, stats, attributes)
    ki_current = parse_int(data.get('ki_current'), stats.ki_current or derived_stats['ki_max'], minimum=0, maximum=GENERIC_NUMERIC_MAX)
    armor_class = parse_int(data.get('armor_class'), stats.armor_class or 0, minimum=0, maximum=GENERIC_NUMERIC_MAX)
    hungry = parse_int(data.get('hungry'), stats.hungry or 0, minimum=0, maximum=100)
    stats.hp_current = min(hp_current, hp_max)
    stats.mana_current = min(mana_current, mana_max)
    stats.ki_current = max(ki_current, 0)
    stats.armor_class = armor_class
    stats.hungry = min(max(hungry, 0), 100)
    db.session.commit()
    recompute_character_formulas(lobby_id, target_user_id, actor_id=user.id)
    stats = ensure_character_stats(target_user_id)
    return jsonify({
        'ok': True,
        'stats': {
            'strength': stats.strength,
            'hp_current': stats.hp_current,
            'hp_max': stats.hp_max,
            'mana_current': stats.mana_current,
            'mana_max': stats.mana_max,
            'ki_current': stats.ki_current,
            'ki_max': derived_stats['ki_max'],
            'speed': derived_stats['speed'],
            'armor_class': stats.armor_class,
            'hungry': stats.hungry,
            'hp_head': stats.hp_head,
            'hp_torso': stats.hp_torso,
            'hp_belly': stats.hp_belly,
            'hp_left_arm': stats.hp_left_arm,
            'hp_right_arm': stats.hp_right_arm,
            'hp_left_leg': stats.hp_left_leg,
            'hp_right_leg': stats.hp_right_leg,
            'blood': stats.blood,
            'reason': stats.reason,
        },
    })


def _require_formula_membership(user: User, lobby_id: int, character_id: int):
    viewer_membership = LobbyMember.query.filter_by(
        lobby_id=lobby_id,
        user_id=user.id,
    ).first()
    if not viewer_membership:
        return None, (jsonify({'ok': False, 'error': 'forbidden'}), 403)
    target_membership = LobbyMember.query.filter_by(
        lobby_id=lobby_id,
        user_id=character_id,
    ).first()
    if not target_membership:
        return None, (jsonify({'ok': False, 'error': 'not_in_lobby'}), 403)
    return target_membership, None


def _require_formula_view_permission(user: User, lobby_id: int, character_id: int):
    if not is_master(user, lobby_id) and user.id != character_id:
        return (jsonify({'ok': False, 'error': 'forbidden'}), 403)
    _membership, error_response = _require_formula_membership(user, lobby_id, character_id)
    if error_response:
        return error_response
    return None


def _require_formula_edit_permission(user: User, lobby_id: int, character_id: int):
    if not is_master(user, lobby_id):
        return (jsonify({'ok': False, 'error': 'forbidden'}), 403)
    _membership, error_response = _require_formula_membership(user, lobby_id, character_id)
    if error_response:
        return error_response
    return None


def build_body_armor_payload(user_id, lobby_id, viewer, *, instances=None, attributes=None, overrides=None):
    attributes = attributes or ensure_character_attributes(user_id)
    if instances is None:
        instances = ItemInstance.query.options(joinedload(ItemInstance.definition)).filter_by(owner_id=user_id).all()
    dex_modifier = compute_attribute_modifiers(attributes, resolve_attribute_formula())['dex']
    contexts = body_armor_contexts(instances, dex_modifier, mastery_from_attributes(attributes))
    formulas = get_character_formulas(lobby_id, user_id) if lobby_id else {}
    if overrides:
        formulas.update(overrides)
    can_manage = bool(viewer and is_master(viewer, lobby_id))
    values, visible_formulas, errors = {}, {}, {}
    for part in BODY_PARTS:
        expression = formulas.get('ac_' + part)
        if not expression or expression == LEGACY_ARMOR_FORMULA:
            expression = DEFAULT_ARMOR_FORMULA
        try:
            values[part] = evaluate_stat_formula(expression, contexts[part])
            if not math.isfinite(values[part]):
                raise StatFormulaError('Formula result must be finite.')
        except (StatFormulaError, ValueError, ArithmeticError) as exc:
            values[part] = evaluate_stat_formula(DEFAULT_ARMOR_FORMULA, contexts[part])
            if can_manage:
                errors[part] = str(exc)
        if can_manage:
            visible_formulas[part] = expression
    payload = {'values': values}
    if can_manage:
        payload.update(formulas=visible_formulas, errors=errors)
    return payload


@app.route('/api/lobby/<int:lobby_id>/character/<int:user_id>/armor-class', methods=['GET', 'POST'])
def body_armor_api(lobby_id, user_id):
    user = require_user()
    target = LobbyMember.query.filter_by(lobby_id=lobby_id, user_id=user_id).first()
    if target is None or not can_view_inventory(user, user_id, lobby_id):
        return jsonify({'error': 'forbidden'}), 403
    if request.method == 'GET':
        return jsonify(build_body_armor_payload(user_id, lobby_id, user))
    if not is_master(user, lobby_id):
        return jsonify({'error': 'forbidden'}), 403
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data or set(data) - set(BODY_PARTS):
        return jsonify({'error': 'invalid_body_parts'}), 400
    overrides = {}
    for part, expression in data.items():
        if not isinstance(expression, str) or len(expression) > 1000:
            return jsonify({'error': 'invalid_formula', 'part': part}), 400
        expression = expression.strip()
        try:
            validate_stat_formula(expression or DEFAULT_ARMOR_FORMULA, ARMOR_VARIABLES)
        except StatFormulaError as exc:
            return jsonify({'error': str(exc), 'part': part}), 400
        overrides['ac_' + part] = expression
    # Evaluate before committing: invalid updates cannot replace a working formula.
    candidate = build_body_armor_payload(user_id, lobby_id, user, overrides=overrides)
    failed = {part: error for part, error in candidate.get('errors', {}).items() if part in data}
    if failed:
        return jsonify({'error': 'invalid_formula', 'details': failed}), 400
    for field_key, expression in overrides.items():
        if expression:
            upsert_character_formula(lobby_id, user_id, field_key, expression)
        else:
            delete_character_formula(lobby_id, user_id, field_key)
    db.session.commit()
    return jsonify({'ok': True, 'body_armor': candidate})


def parse_armor_coverage(data, definition=None):
    if 'armor_coverage' not in data:
        return definition.armor_coverage if definition else None
    raw = data.get('armor_coverage')
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raise ValueError('invalid_armor_coverage')
    if raw is None:
        return None
    if not isinstance(raw, list) or len(raw) > len(BODY_PARTS) or any(not isinstance(part, str) or part not in BODY_PARTS for part in raw):
        raise ValueError('invalid_armor_coverage')
    return json.dumps(list(dict.fromkeys(raw)))


def parse_body_armor_fields(data, definition=None):
    raw = data.get('armor_ac', definition.armor_ac if definition else None)
    if raw is None or raw == '':
        base = None
    else:
        if isinstance(raw, bool) or not str(raw).isdigit():
            raise ValueError('invalid_armor_ac')
        base = int(raw)
        if base > GENERIC_NUMERIC_MAX:
            raise ValueError('invalid_armor_ac')
    weight_class = data.get('armor_weight_class', (definition.armor_weight_class or 'light') if definition else 'light')
    if not isinstance(weight_class, str) or weight_class not in ARMOR_CLASSES:
        raise ValueError('invalid_armor_weight_class')
    return base, weight_class


@app.route('/api/lobby/<int:lobby_id>/character/<int:user_id>/formulas')
def lobby_character_formulas_api(lobby_id: int, user_id: int):
    user = require_user()
    error_response = _require_formula_view_permission(user, lobby_id, user_id)
    if error_response:
        return error_response
    formulas = get_character_formulas(lobby_id, user_id)
    payload = {}
    for key in CHARACTER_FORMULA_FIELD_MAP:
        formula_text = formulas.get(key)
        if is_master(user, lobby_id):
            payload[key] = {'has_formula': bool(formula_text), 'formula': formula_text or ''}
        else:
            payload[key] = {'has_formula': bool(formula_text)}
    return jsonify({'ok': True, 'formulas': payload})


@app.route('/api/lobby/<int:lobby_id>/character/<int:user_id>/formulas/set', methods=['POST'])
def lobby_character_formulas_set_api(lobby_id: int, user_id: int):
    user = require_user()
    error_response = _require_formula_edit_permission(user, lobby_id, user_id)
    if error_response:
        return error_response
    data = request.get_json(silent=True) or {}
    field_key = (data.get('field_key') or '').strip()
    formula_text = (data.get('formula') or '').strip()
    if field_key not in CHARACTER_FORMULA_FIELD_MAP:
        return jsonify({'ok': False, 'error': 'invalid_field'}), 400
    if formula_text:
        allowed_names = set(STAT_FORMULA_VARIABLE_REGISTRY.keys())
        try:
            validate_stat_formula(formula_text, allowed_names)
        except StatFormulaError as exc:
            error_message = str(exc)
            app.logger.warning(
                'Formula validation error lobby_id=%s character_id=%s stat_name=%s error=%s',
                lobby_id,
                user_id,
                field_key,
                error_message,
            )
            return jsonify({'ok': False, 'error': error_message}), 400
        upsert_character_formula(lobby_id, user_id, field_key, formula_text)
    else:
        delete_character_formula(lobby_id, user_id, field_key)
    db.session.commit()
    results, errors = recompute_character_formulas(
        lobby_id,
        user_id,
        stat_keys=[field_key],
        actor_id=user.id,
    )
    if field_key in errors:
        return jsonify({'ok': False, 'error': errors[field_key]['error']}), 400
    computed = results.get(field_key, {}).get('value')
    if computed is None:
        stats = ensure_character_stats(user_id)
        stat_field = CHARACTER_FORMULA_FIELD_MAP.get(field_key)
        computed = getattr(stats, stat_field) if stat_field else None
    return jsonify({'ok': True, 'computed_value': computed})


@app.route('/api/lobby/<int:lobby_id>/character/<int:user_id>/formulas/recompute', methods=['POST'])
def lobby_character_formulas_recompute_api(lobby_id: int, user_id: int):
    user = require_user()
    error_response = _require_formula_edit_permission(user, lobby_id, user_id)
    if error_response:
        return error_response
    data = request.get_json(silent=True) or {}
    stat_keys = data.get('stat_keys')
    if stat_keys is not None and not isinstance(stat_keys, list):
        return jsonify({'ok': False, 'error': 'invalid_payload'}), 400
    results, errors = recompute_character_formulas(
        lobby_id,
        user_id,
        stat_keys=stat_keys,
        actor_id=user.id,
    )
    ok = not errors
    return jsonify({'ok': ok, 'results': results, 'errors': errors})


@app.route('/api/character/<int:character_id>/formulas')
def get_character_formulas_api(character_id: int):
    user = require_user()
    lobby_id = parse_int(request.args.get('lobby_id'), 0) or current_lobby_id_for(user)
    if not lobby_id:
        return jsonify({'ok': False, 'error': 'missing_lobby'}), 400
    error_response = _require_formula_edit_permission(user, lobby_id, character_id)
    if error_response:
        return error_response
    formulas = get_character_formulas(lobby_id, character_id)
    return jsonify({'ok': True, 'formulas': formulas})


@app.route('/api/character/<int:character_id>/formulas', methods=['POST'])
def save_character_formulas_api(character_id: int):
    user = require_user()
    data = request.get_json(silent=True) or {}
    lobby_id = parse_int(data.get('lobby_id'), 0) or current_lobby_id_for(user)
    if not lobby_id:
        return jsonify({'ok': False, 'error': 'missing_lobby'}), 400
    error_response = _require_formula_edit_permission(user, lobby_id, character_id)
    if error_response:
        return error_response
    formulas = data.get('formulas')
    if not isinstance(formulas, dict):
        return jsonify({'ok': False, 'error': 'invalid_payload'}), 400
    allowed_names = set(STAT_FORMULA_VARIABLE_REGISTRY.keys())
    errors = {}
    for stat_key, formula in formulas.items():
        if stat_key not in CHARACTER_FORMULA_FIELD_MAP:
            errors[stat_key] = {'error': 'Unknown stat key.'}
            continue
        formula_text = (formula or '').strip()
        if not formula_text:
            continue
        try:
            validate_stat_formula(formula_text, allowed_names)
        except StatFormulaError as exc:
            errors[stat_key] = {'error': str(exc)}
    if errors:
        return jsonify({'ok': False, 'error': 'invalid_formula', 'details': errors})
    for stat_key, formula in formulas.items():
        formula_text = (formula or '').strip()
        if not formula_text:
            delete_character_formula(lobby_id, character_id, stat_key)
        else:
            upsert_character_formula(lobby_id, character_id, stat_key, formula_text)
    db.session.commit()
    recompute_character_formulas(lobby_id, character_id, actor_id=user.id)
    return jsonify({'ok': True})


@app.route('/api/character/<int:character_id>/formulas/evaluate', methods=['POST'])
def evaluate_character_formulas_api(character_id: int):
    user = require_user()
    data = request.get_json(silent=True) or {}
    lobby_id = parse_int(data.get('lobby_id'), 0) or current_lobby_id_for(user)
    if not lobby_id:
        return jsonify({'ok': False, 'error': 'missing_lobby'}), 400
    error_response = _require_formula_edit_permission(user, lobby_id, character_id)
    if error_response:
        return error_response
    stat_keys = data.get('stat_keys')
    if stat_keys is not None and not isinstance(stat_keys, list):
        return jsonify({'ok': False, 'error': 'invalid_payload'}), 400
    results, errors = recompute_character_formulas(
        lobby_id,
        character_id,
        stat_keys=stat_keys,
        actor_id=user.id,
    )
    ok = not errors
    return jsonify({'ok': ok, 'results': results, 'errors': errors})


def _require_notes_view_permission(user: User, lobby_id: int, character_id: int):
    viewer_membership = LobbyMember.query.filter_by(
        lobby_id=lobby_id,
        user_id=user.id,
    ).first()
    if not viewer_membership:
        return (jsonify({'ok': False, 'error': 'forbidden'}), 403)
    target_membership = LobbyMember.query.filter_by(
        lobby_id=lobby_id,
        user_id=character_id,
    ).first()
    if not target_membership:
        return (jsonify({'ok': False, 'error': 'not_in_lobby'}), 403)
    return None


def _require_notes_edit_permission(user: User, lobby_id: int, character_id: int):
    error_response = _require_notes_view_permission(user, lobby_id, character_id)
    if error_response:
        return error_response
    if not is_master(user, lobby_id) and user.id != character_id:
        return (jsonify({'ok': False, 'error': 'forbidden'}), 403)
    return None


@app.route('/api/lobby/<int:lobby_id>/character/<int:user_id>/notes')
def lobby_character_notes_get_api(lobby_id: int, user_id: int):
    user = require_user()
    error_response = _require_notes_view_permission(user, lobby_id, user_id)
    if error_response:
        return error_response
    record = CharacterNote.query.filter_by(lobby_id=lobby_id, user_id=user_id).first()
    return jsonify({
        'ok': True,
        'notes_text': record.notes_text if record else '',
        'updated_at': record.updated_at.isoformat() if record else None,
    })


@app.route('/api/lobby/<int:lobby_id>/character/<int:user_id>/notes', methods=['POST'])
def lobby_character_notes_set_api(lobby_id: int, user_id: int):
    user = require_user()
    error_response = _require_notes_edit_permission(user, lobby_id, user_id)
    if error_response:
        return error_response
    data = request.get_json(silent=True) or {}
    notes_text = data.get('notes_text')
    if notes_text is None:
        return jsonify({'ok': False, 'error': 'invalid_payload'}), 400
    record = CharacterNote.query.filter_by(lobby_id=lobby_id, user_id=user_id).first()
    if record:
        record.notes_text = notes_text
    else:
        record = CharacterNote(
            lobby_id=lobby_id,
            user_id=user_id,
            notes_text=notes_text,
        )
        db.session.add(record)
    db.session.commit()
    return jsonify({'ok': True, 'updated_at': record.updated_at.isoformat()})


@app.route('/api/lobby/<int:lobby_id>/notes/roll', methods=['POST'])
def lobby_notes_roll_api(lobby_id: int):
    user = require_user()
    data = request.get_json(silent=True) or {}
    target_user_id = parse_int(data.get('user_id'), 0)
    roll_text = (data.get('roll_text') or '').strip()
    if not target_user_id or not roll_text:
        return jsonify({'ok': False, 'error': 'invalid_payload'}), 400
    error_response = _require_notes_edit_permission(user, lobby_id, target_user_id)
    if error_response:
        return error_response
    message = create_roll_chat_message(
        lobby_id,
        user,
        roll_text,
        target_user_id=target_user_id,
    )
    db.session.commit()
    return jsonify({'ok': True, 'message': serialize_chat_message(message)})


@app.route('/api/master/set_class', methods=['POST'])
def set_character_class():
    user = require_user()
    data = request.get_json(silent=True) or {}
    lobby_id = parse_int(data.get('lobby_id'), 0) or current_lobby_id_for(user)
    if not is_master(user, lobby_id):
        return jsonify({'error': 'forbidden'}), 403
    target_user_id = parse_int(data.get('user_id'), 0)
    class_name = (data.get('class_name') or '').strip()
    if not target_user_id or class_name not in CHARACTER_CLASSES:
        return jsonify({'error': 'invalid_payload'}), 400
    target_membership = LobbyMember.query.filter_by(
        lobby_id=lobby_id,
        user_id=target_user_id,
    ).first()
    if not target_membership:
        return jsonify({'error': 'not_in_lobby'}), 403
    target_user = User.query.get(target_user_id)
    if not target_user:
        return jsonify({'error': 'not_found'}), 404
    target_user.character_class = class_name
    db.session.commit()
    stats = ensure_character_stats(target_user_id)
    attributes = ensure_character_attributes(target_user_id)
    derived_stats = compute_character_derived_stats(target_user, stats, attributes)
    if stats.ki_current != derived_stats['ki_current']:
        stats.ki_current = max(derived_stats['ki_current'], 0)
        db.session.commit()
    return jsonify({'ok': True, 'character_class': target_user.character_class})


def _require_profile_edit_permission(user: User, lobby_id: int, character_id: int):
    viewer_membership = LobbyMember.query.filter_by(
        lobby_id=lobby_id,
        user_id=user.id,
    ).first()
    if not viewer_membership:
        return (jsonify({'ok': False, 'error': 'forbidden'}), 403)
    target_membership = LobbyMember.query.filter_by(
        lobby_id=lobby_id,
        user_id=character_id,
    ).first()
    if not target_membership:
        return (jsonify({'ok': False, 'error': 'not_in_lobby'}), 403)
    if not is_master(user, lobby_id) and user.id != character_id:
        return (jsonify({'ok': False, 'error': 'forbidden'}), 403)
    return None


@app.route('/api/lobby/<int:lobby_id>/character/<int:user_id>/profile', methods=['POST'])
def update_character_profile(lobby_id: int, user_id: int):
    user = require_user()
    error_response = _require_profile_edit_permission(user, lobby_id, user_id)
    if error_response:
        return error_response
    data = request.get_json(silent=True) or {}
    race = data.get('race')
    if 'mastery' in data:
        return jsonify({'ok': False, 'error': 'mastery_is_derived'}), 400
    ki_current = data.get('ki_current')
    health_fields = {
        'hp_head',
        'hp_torso',
        'hp_belly',
        'hp_left_arm',
        'hp_right_arm',
        'hp_left_leg',
        'hp_right_leg',
        'blood',
        'reason',
    }
    has_health_update = any(field in data for field in health_fields)
    if race is None and ki_current is None and not has_health_update:
        return jsonify({'ok': False, 'error': 'invalid_payload'}), 400
    attributes = ensure_character_attributes(user_id)
    if race is not None:
        selected_race = normalize_race(race)
        if not selected_race:
            return jsonify({'error': 'invalid_race'}), 400
        attributes.race = selected_race
    db.session.commit()
    target_user = User.query.get(user_id)
    if not target_user:
        return jsonify({'ok': False, 'error': 'not_found'}), 404
    stats = ensure_character_stats(user_id)
    derived_stats = compute_character_derived_stats(target_user, stats, attributes)
    if ki_current is not None:
        ki_value = parse_int(ki_current, stats.ki_current or derived_stats['ki_max'], minimum=0)
        stats.ki_current = max(ki_value, 0)
    elif stats.ki_current != derived_stats['ki_current']:
        stats.ki_current = max(derived_stats['ki_current'], 0)
    for field in health_fields:
        if field not in data:
            continue
        value = parse_int(data.get(field), getattr(stats, field) or 0, minimum=0)
        if field == 'reason':
            value = min(max(value, 0), 100)
        setattr(stats, field, value)
    db.session.commit()
    return jsonify({
        'ok': True,
        'weight': build_weight_payload(user_id),
        'attributes': build_attributes_payload(user_id, user, lobby_id),
        'stats': {
            'strength': stats.strength,
            'hp_current': stats.hp_current,
            'hp_max': stats.hp_max,
            'mana_current': stats.mana_current,
            'mana_max': stats.mana_max,
            'ki_current': stats.ki_current,
            'ki_max': derived_stats['ki_max'],
            'speed': derived_stats['speed'],
            'armor_class': stats.armor_class,
            'hungry': stats.hungry,
            'hp_head': stats.hp_head,
            'hp_torso': stats.hp_torso,
            'hp_belly': stats.hp_belly,
            'hp_left_arm': stats.hp_left_arm,
            'hp_right_arm': stats.hp_right_arm,
            'hp_left_leg': stats.hp_left_leg,
            'hp_right_leg': stats.hp_right_leg,
            'blood': stats.blood,
            'reason': stats.reason,
        },
    })


@app.route('/api/lobby/<int:lobby_id>/character/<int:user_id>/conditions', methods=['POST'])
def update_character_conditions(lobby_id: int, user_id: int):
    user = require_user()
    if not is_master(user, lobby_id):
        return jsonify({'error': 'forbidden'}), 403
    if not LobbyMember.query.filter_by(lobby_id=lobby_id, user_id=user_id).first():
        return jsonify({'error': 'not_in_lobby'}), 403
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data or set(data) - {'debuffs', 'diseases'}:
        return jsonify({'error': 'invalid_payload'}), 400
    if any(not isinstance(value, str) or len(value) > 5000 for value in data.values()):
        return jsonify({'error': 'invalid_conditions'}), 400
    attributes = ensure_character_attributes(user_id)
    for key, value in data.items():
        setattr(attributes, key, value.strip())
    db.session.commit()
    return jsonify({'ok': True, 'attributes': build_attributes_payload(user_id, user, lobby_id)})


@app.route('/api/master/attributes/update', methods=['POST'])
def update_character_attributes():
    user = require_user()
    data = request.get_json(silent=True) or {}
    lobby_id = parse_int(data.get('lobby_id'), 0) or current_lobby_id_for(user)
    if not is_master(user, lobby_id):
        return jsonify({'error': 'forbidden'}), 403
    target_user_id = parse_int(data.get('user_id'), 0)
    if not target_user_id:
        return jsonify({'error': 'invalid_user'}), 400
    target_membership = LobbyMember.query.filter_by(
        lobby_id=lobby_id,
        user_id=target_user_id,
    ).first()
    if not target_membership:
        return jsonify({'error': 'not_in_lobby'}), 403
    attributes = ensure_character_attributes(target_user_id)
    if 'race' in data:
        selected_race = normalize_race(data.get('race'))
        if not selected_race:
            return jsonify({'error': 'invalid_race'}), 400
        attributes.race = selected_race
    if 'mastery' in data:
        return jsonify({'error': 'mastery_is_derived'}), 400
    for stat_key, column in ATTRIBUTE_COLUMN_MAP.items():
        if stat_key in data:
            value = parse_int(data.get(stat_key), getattr(attributes, column), minimum=0)
            setattr(attributes, column, value)
    attributes.mastery = mastery_from_attributes(attributes)
    db.session.commit()
    recompute_character_formulas(lobby_id, target_user_id, actor_id=user.id)
    viewer = user
    stats = ensure_character_stats(target_user_id)
    target_user = User.query.get(target_user_id)
    derived_stats = compute_character_derived_stats(target_user, stats, attributes)
    if stats.ki_current != derived_stats['ki_current']:
        stats.ki_current = max(derived_stats['ki_current'], 0)
        db.session.commit()
    return jsonify({
        'ok': True,
        'weight': build_weight_payload(target_user_id),
        'attributes': build_attributes_payload(target_user_id, viewer, lobby_id),
        'body_armor': build_body_armor_payload(target_user_id, lobby_id, viewer),
        'stats': {
            'strength': stats.strength,
            'hp_current': stats.hp_current,
            'hp_max': stats.hp_max,
            'mana_current': stats.mana_current,
            'mana_max': stats.mana_max,
            'ki_current': stats.ki_current,
            'ki_max': derived_stats['ki_max'],
            'speed': derived_stats['speed'],
            'armor_class': stats.armor_class,
            'hungry': stats.hungry,
            'hp_head': stats.hp_head,
            'hp_torso': stats.hp_torso,
            'hp_belly': stats.hp_belly,
            'hp_left_arm': stats.hp_left_arm,
            'hp_right_arm': stats.hp_right_arm,
            'hp_left_leg': stats.hp_left_leg,
            'hp_right_leg': stats.hp_right_leg,
            'blood': stats.blood,
            'reason': stats.reason,
        },
    })


@app.route('/api/master/attributes/formula', methods=['POST'])
def update_attribute_formula():
    user = require_user()
    data = request.get_json(silent=True) or {}
    lobby_id = parse_int(data.get('lobby_id'), 0) or current_lobby_id_for(user)
    if not is_master(user, lobby_id):
        return jsonify({'error': 'forbidden'}), 403
    formula = (data.get('formula') or '').strip()
    if not formula:
        return jsonify({'error': 'invalid_formula'}), 400
    if len(formula) > 120:
        return jsonify({'error': 'invalid_formula'}), 400
    try:
        compute_attribute_modifier(10, formula)
    except FormulaError:
        return jsonify({'error': 'invalid_formula'}), 400
    record = ensure_attribute_formula()
    record.formula = formula
    db.session.commit()
    return jsonify({'ok': True, 'formula': record.formula})



@app.route('/api/inventory/drop', methods=['POST'])
def drop_inventory_item():
    user = require_user()
    data = request.get_json(silent=True) or {}
    item_id = parse_int(data.get('item_id'), 0)
    version = parse_int(data.get('version'), 0)

    instance = ItemInstance.query.get(item_id)
    if not instance:
        return jsonify({'error': 'not_found'}), 404
    lobby_id = current_lobby_id_for(user)
    if not can_edit_inventory(user, instance.owner_id, lobby_id):
        return jsonify({'error': 'forbidden'}), 403
    if not _require_version(version):
        return jsonify({'error': 'missing_version'}), 400
    if not _assert_version(instance, version):
        return jsonify({'error': 'conflict'}), 409
    item_name = item_display_name(instance)
    amount = instance.amount
    if is_master(user, lobby_id):
        if lobby_id:
            create_chat_message(
                lobby_id,
                user.id,
                f'{user.nickname} dropped {item_name} x{amount}',
                is_system=True,
            )
        db.session.delete(instance)
        db.session.commit()
        return jsonify({'ok': True})

    master_id = master_user_id(lobby_id)
    if not master_id:
        return jsonify({'ok': False, 'error': 'missing_master'}), 400
    temp_instance = PlacementPreview(
        owner_id=master_id,
        definition=instance.definition,
    )
    placement = find_preferred_placement(temp_instance, master_id)
    if not placement:
        if inventory_logger.handlers:
            inventory_logger.error('Drop failed: no space in master inventory for item %s', instance.id)
        return jsonify({'ok': False, 'error': 'no_space'}), 400
    target_container, x, y, rotation_value = placement
    instance.owner_id = master_id
    instance.container_i = target_container
    instance.pos_x, instance.pos_y = x, y
    instance.rotated = rotation_value
    instance.version += 1
    if lobby_id:
        create_chat_message(
            lobby_id,
            user.id,
            f'{user.nickname} dropped {item_name} x{amount}',
            is_system=True,
        )
    db.session.commit()
    return jsonify({'ok': True})


@app.route('/api/inventory/transfer', methods=['POST'])
def transfer_inventory_item():
    user = require_user()
    data = request.get_json(silent=True) or {}
    item_id = parse_int(data.get('item_id'), 0)
    recipient_id = parse_int(data.get('recipient_id'), 0)
    amount = parse_int(data.get('amount'), 1, minimum=1)
    version = parse_int(data.get('version'), 0)
    lobby_id = parse_int(data.get('lobby_id'), 0) or current_lobby_id_for(user)

    instance = ItemInstance.query.get(item_id)
    if not instance:
        return jsonify({'error': 'not_found'}), 404
    if not lobby_id:
        log_debug('Transfer failed: missing lobby for item %s', item_id)
        return jsonify({'error': 'missing_lobby'}), 400
    if not can_edit_inventory(user, instance.owner_id, lobby_id):
        log_debug('Transfer failed: user %s cannot transfer item %s', user.id, item_id)
        return jsonify({'error': 'forbidden'}), 403
    if not _require_version(version):
        log_debug('Transfer failed: missing version for item %s', item_id)
        return jsonify({'error': 'missing_version'}), 400
    if not _assert_version(instance, version):
        return jsonify({'error': 'conflict'}), 409
    if recipient_id == instance.owner_id or not recipient_id:
        log_debug('Transfer failed: invalid recipient %s for item %s', recipient_id, item_id)
        return jsonify({'error': 'invalid_recipient'}), 400
    recipient = User.query.get(recipient_id)
    if not recipient:
        log_debug('Transfer failed: recipient %s not found', recipient_id)
        return jsonify({'error': 'invalid_recipient'}), 400
    sender_membership = LobbyMember.query.filter_by(
        lobby_id=lobby_id,
        user_id=instance.owner_id,
    ).first()
    recipient_membership = LobbyMember.query.filter_by(
        lobby_id=lobby_id,
        user_id=recipient_id,
    ).first()
    if not sender_membership or not recipient_membership:
        log_debug(
            'Transfer failed: sender membership %s or recipient membership %s missing in lobby %s',
            sender_membership is not None,
            recipient_membership is not None,
            lobby_id,
        )
        return jsonify({'error': 'not_in_lobby'}), 403
    if amount > instance.amount:
        log_debug('Transfer failed: amount %s exceeds instance amount %s', amount, instance.amount)
        return jsonify({'error': 'invalid_amount'}), 400
    if amount < instance.amount and not stackable_type(instance.definition):
        log_debug('Transfer failed: non-stackable amount %s for item %s', amount, item_id)
        return jsonify({'error': 'invalid_amount'}), 400
    max_amount = normalized_max_amount(instance.definition)
    if amount > max_amount and stackable_type(instance.definition):
        log_debug('Transfer failed: amount %s exceeds max stack %s', amount, max_amount)
        return jsonify({'error': 'invalid_amount'}), 400

    temp_instance = PlacementPreview(
        owner_id=recipient_id,
        definition=instance.definition,
    )
    placement = find_preferred_placement(temp_instance, recipient_id)
    if not placement:
        log_debug('Transfer failed: no space for recipient %s', recipient_id)
        return jsonify({'error': 'no_space'}), 400

    target_container, x, y, rotation_value = placement
    item_name = item_display_name(instance)
    if amount == instance.amount:
        instance.owner_id = recipient_id
        instance.container_i = target_container
        instance.pos_x, instance.pos_y = x, y
        instance.rotated = rotation_value
    else:
        instance.amount = normalize_stack_amount(instance.definition, instance.amount - amount)
        new_instance = ItemInstance(
            owner_id=recipient_id,
            template_id=instance.template_id,
            container_i=target_container,
            pos_x=x,
            pos_y=y,
            rotated=rotation_value,
            str_current=instance.str_current,
            amount=amount,
            custom_name=instance.custom_name,
            custom_description=instance.custom_description,
        )
        db.session.add(new_instance)
    instance.version += 1
    if lobby_id:
        create_chat_message(
            lobby_id,
            user.id,
            f'{user.nickname} transferred {item_name} x{amount} to {recipient.nickname}',
            is_system=True,
        )
    db.session.commit()
    return jsonify({'status': 'ok'})


def valid_item_csrf():
    csrf = session.get('item_photo_csrf')
    supplied = request.headers.get('X-Item-CSRF', '')
    return bool(csrf and secrets.compare_digest(csrf.encode(), supplied.encode()))


def apply_item_photo(definition, type_id, data):
    source = request.files.get('image')
    if source is None and 'show_icon' not in data:
        return None
    if not valid_item_csrf():
        return jsonify(error='csrf'), 403
    if 'show_icon' in data:
        flag = str(data.get('show_icon')).lower()
        if flag not in {'1', '0', 'true', 'false'}:
            return jsonify(error='invalid_icon'), 400
        definition.show_icon = flag in {'1', 'true'}
    if source is not None:
        upload = app.extensions.get('drive_item_upload')
        if not upload:
            return jsonify(error='drive_setup'), 503
        # Only switch the template reference on commit. A failed write leaves the old file intact.
        key = uuid4().hex
        try:
            upload(type_id, key, source)
        except ItemPhotoError as error:
            return jsonify(error=error.code), error.status
        definition.photo_key = key
    return None


@app.route('/api/master/item_template/create', methods=['POST'])
def create_item_template():
    user = require_user()
    data = request.get_json(silent=True) if request.is_json else request.form
    lobby_id = parse_int(data.get('lobby_id'), 0)
    if not is_master(user, lobby_id):
        return jsonify({'error': 'forbidden'}), 403
    name = limit_text(data.get('name'), 120)
    description = limit_text(data.get('description'), GENERIC_TEXT_MAX_LENGTH) or 'Опис не додано.'
    type_name = (data.get('type') or 'other').strip().lower()
    quality = (data.get('quality') or 'common').strip().lower()
    grade = parse_grade_value(data.get('grade'))
    width = parse_int(data.get('width'), 1, minimum=1, maximum=GENERIC_NUMERIC_MAX)
    height = parse_int(data.get('height'), 1, minimum=1, maximum=GENERIC_NUMERIC_MAX)
    weight = float(data.get('weight') or 0)
    max_durability_input = data.get('max_durability')
    try:
        max_durability_value = parse_optional_int(max_durability_input, minimum=0, maximum=GENERIC_NUMERIC_MAX)
    except ValueError:
        return jsonify({'error': 'invalid_max_durability'}), 400
    max_durability = parse_int(max_durability_input, 1, minimum=0, maximum=GENERIC_NUMERIC_MAX)
    max_amount = parse_int(data.get('max_amount'), 1, minimum=1, maximum=GENERIC_NUMERIC_MAX)
    is_cloth = str(data.get('is_cloth') or '').strip().lower() in {'1', 'true', 'yes', 'on'}
    bag_width = parse_int(data.get('bag_width'), 0, minimum=0, maximum=GENERIC_NUMERIC_MAX)
    bag_height = parse_int(data.get('bag_height'), 0, minimum=0, maximum=GENERIC_NUMERIC_MAX)
    fast_w = parse_int(data.get('fast_w'), 0, minimum=0, maximum=GENERIC_NUMERIC_MAX)
    fast_h = parse_int(data.get('fast_h'), 0, minimum=0, maximum=GENERIC_NUMERIC_MAX)
    ammo_type_raw = (data.get('ammo_type') or '').strip()
    try:
        armor_ac, armor_weight_class = parse_body_armor_fields(data)
        armor_coverage = parse_armor_coverage(data)
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    armor_class_part = (data.get('armor_class_part') or '').strip()
    armor_class_min = parse_int(data.get('armor_class_min'), 0, minimum=0, maximum=GENERIC_NUMERIC_MAX)
    armor_class_max = parse_int(data.get('armor_class_max'), 0, minimum=0, maximum=GENERIC_NUMERIC_MAX)
    issue_to = parse_int(data.get('issue_to'), 0)
    issue_amount = parse_int(data.get('issue_amount'), 1, minimum=1, maximum=GENERIC_NUMERIC_MAX)
    durability_current = data.get('durability_current')
    durability_current_value = parse_int(durability_current, 0, maximum=GENERIC_NUMERIC_MAX) if durability_current is not None else None
    random_durability = str(data.get('random_durability') or '').strip().lower() in {'1', 'true', 'yes', 'on'}

    if not name:
        return jsonify({'error': 'missing_name'}), 400
    if quality not in QUALITY_LEVELS:
        quality = 'common'
    if type_name == 'cloth':
        is_cloth = True
    if type_name == 'belt':
        is_cloth = True
    if type_name == 'weapon':
        if max_durability_value is None or max_durability_value < 1:
            return jsonify({'error': 'invalid_max_durability'}), 400
    ammo_type = ammo_type_raw or None
    armor_class_part_value = armor_class_part if armor_class_part in {'head', 'shirt', 'pants', 'armor', 'boots'} else None
    if armor_class_part_value and armor_class_max < armor_class_min:
        armor_class_max = armor_class_min
    if type_name not in {'weapon', 'ammo'}:
        ammo_type = None
    if type_name == 'ammo' and not ammo_type:
        return jsonify({'error': 'missing_ammo_type'}), 400

    image_path = None
    item_type = get_or_create_item_type(type_name)
    if type_name == 'weapon':
        item_type.stackable = False
        max_amount = 1
    if max_amount > 1:
        item_type.stackable = True
    if item_type.stackable and item_type.has_durability:
        item_type.has_durability = False
    if item_type.stackable:
        if max_amount < 1:
            log_debug('Item template create failed: invalid max amount %s for type %s', max_amount, type_name)
            return jsonify({'error': 'invalid_max_amount'}), 400
        item_type.max_amount = max(item_type.max_amount or 1, max_amount)
        max_durability = None
    else:
        if type_name in DURABLE_ITEM_TYPES:
            item_type.has_durability = True
        if item_type.has_durability:
            max_durability = max(max_durability, 1)
        else:
            max_durability = None
        max_amount = 1
    definition = ItemDefinition(
        name=name,
        description=description,
        image_path=image_path,
        w=width,
        h=height,
        weight=weight,
        max_durability=max_durability,
        max_stack=max_amount,
        quality=quality,
        grade=grade,
        is_cloth=is_cloth,
        bag_width=bag_width if is_cloth and bag_width > 0 else None,
        bag_height=bag_height if is_cloth and bag_height > 0 else None,
        fast_w=fast_w if type_name == 'belt' and fast_w > 0 else None,
        fast_h=fast_h if type_name == 'belt' and fast_h > 0 else None,
        ammo_type=ammo_type,
        armor_coverage=armor_coverage,
        armor_ac=armor_ac,
        armor_weight_class=armor_weight_class,
        armor_class_part=armor_class_part_value,
        armor_class_min=armor_class_min if armor_class_part_value else None,
        armor_class_max=armor_class_max if armor_class_part_value else None,
        item_type=item_type,
    )
    # New templates must not inherit old Drive records when SQLite reuses an ID.
    definition.photo_key = uuid4().hex
    db.session.add(definition)
    db.session.flush()

    issued_instance_id = None
    if issue_to:
        recipient_membership = LobbyMember.query.filter_by(
            lobby_id=lobby_id,
            user_id=issue_to,
        ).first()
        if not recipient_membership:
            log_debug('Item template issue failed: target user %s not in lobby %s', issue_to, lobby_id)
            db.session.rollback()
            return jsonify({'error': 'invalid_recipient'}), 400
        stack_amounts = split_stack_amounts(definition, issue_amount)
        created_instances = []
        for stack_amount in stack_amounts:
            temp_instance = PlacementPreview(
                owner_id=issue_to,
                definition=definition,
            )
            placement = find_preferred_placement(temp_instance, issue_to)
            if not placement:
                log_debug('Item template issue failed: no space for user %s', issue_to)
                db.session.rollback()
                return jsonify({'error': 'no_space'}), 400
            resolved_durability = resolve_durability_value(
                definition,
                durability_current_value,
                randomize=random_durability,
            )
            container_id, pos_x, pos_y, rotation = placement
            new_instance = ItemInstance(
                owner_id=issue_to,
                template_id=definition.id,
                container_i=container_id,
                pos_x=pos_x,
                pos_y=pos_y,
                rotated=rotation,
                str_current=resolved_durability,
                amount=stack_amount,
            )
            db.session.add(new_instance)
            db.session.flush()
            created_instances.append(new_instance)
        if created_instances:
            issued_instance_id = created_instances[0].id

    error = apply_item_photo(definition, item_type.id, data)
    if error:
        db.session.rollback()
        return error
    try:
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        if inventory_logger.handlers:
            inventory_logger.error('Item template create failed: %s', exc)
        return jsonify({'error': 'db_error'}), 500
    return jsonify({'status': 'ok', 'template_id': definition.id, 'instance_id': issued_instance_id})


@app.route('/api/master/item_template/search')
def search_item_templates():
    user = require_user()
    lobby_id = parse_int(request.args.get('lobby_id'), 0)
    if not is_master(user, lobby_id):
        return jsonify({'error': 'forbidden'}), 403
    query = (request.args.get('q') or '').strip()
    if not query:
        return jsonify({'ok': True, 'results': []})
    query_lower = query.lower()
    query_id = None
    if query.isdigit():
        try:
            query_id = int(query)
        except ValueError:
            query_id = None
    definitions = ItemDefinition.query.options(load_only(ItemDefinition.id, ItemDefinition.name)).order_by(ItemDefinition.id).yield_per(100)
    scored = []
    for definition in definitions:
        name = definition.name or ''
        name_lower = name.lower()
        id_text = str(definition.id)
        matched = False
        score = 0.0
        if query_id is not None and definition.id == query_id:
            matched = True
            score = 2.0
        elif query_id is not None and query_lower in id_text:
            matched = True
            score = 1.2
        if query_lower in name_lower:
            matched = True
            name_score = difflib.SequenceMatcher(None, query_lower, name_lower).ratio()
            if name_lower.startswith(query_lower):
                name_score += 0.3
            score = max(score, name_score)
        if not matched:
            continue
        scored.append((score, name_lower, definition))
        scored.sort(key=lambda entry: (-entry[0], entry[1]))
        del scored[5:]
    scored.sort(key=lambda entry: (-entry[0], entry[1]))
    results = [definition for _score, _name, definition in scored[:5]]
    payload = []
    for definition in results:
        payload.append({
            'id': definition.id,
            'name': definition.name,
            'type': definition.item_type.name if definition.item_type else '',
            'quality': definition.quality,
            'max_durability': definition.max_durability,
            'armor_class': {
                'part': definition.armor_class_part,
                'min': definition.armor_class_min,
                'max': definition.armor_class_max,
            'ac': definition.armor_ac,
            'weight_class': definition.armor_weight_class or 'light',
            'coverage': definition_coverage(definition),
            },
        })
    return jsonify({'ok': True, 'results': payload})


@app.route('/api/master/item_template/<int:template_id>')
def get_item_template(template_id: int):
    user = require_user()
    lobby_id = parse_int(request.args.get('lobby_id'), 0)
    if not is_master(user, lobby_id):
        return jsonify({'error': 'forbidden'}), 403
    definition = ItemDefinition.query.get(template_id)
    if not definition:
        return jsonify({'error': 'not_found'}), 404
    return jsonify({
        'ok': True,
        'template': serialize_item_definition(definition),
    })


@app.route('/api/master/item_template/update', methods=['POST'])
def update_item_template():
    user = require_user()
    data = (request.get_json(silent=True) or {}) if request.is_json else request.form
    lobby_id = parse_int(data.get('lobby_id'), 0)
    if not is_master(user, lobby_id):
        return jsonify({'error': 'forbidden'}), 403
    if not request.is_json and not valid_item_csrf():
        return jsonify(error='csrf'), 403
    template_id = parse_int(data.get('template_id'), 0)
    if not template_id:
        return jsonify({'error': 'invalid_template'}), 400
    definition = ItemDefinition.query.get(template_id)
    if not definition:
        return jsonify({'error': 'not_found'}), 404
    new_id = parse_int(data.get('new_id'), template_id, maximum=GENERIC_NUMERIC_MAX)
    name = limit_text(data.get('name'), 120)
    description = limit_text(data.get('description'), GENERIC_TEXT_MAX_LENGTH) or 'Опис не додано.'
    type_name = (data.get('type') or '').strip().lower() or 'other'
    quality = (data.get('quality') or 'common').strip().lower()
    grade = parse_grade_value(data.get('grade'))
    width = parse_int(data.get('width'), definition.w or 1, minimum=1, maximum=GENERIC_NUMERIC_MAX)
    height = parse_int(data.get('height'), definition.h or 1, minimum=1, maximum=GENERIC_NUMERIC_MAX)
    weight = float(data.get('weight') or 0)
    max_durability_input = data.get('max_durability')
    try:
        max_durability_value = parse_optional_int(max_durability_input, minimum=0, maximum=GENERIC_NUMERIC_MAX)
    except ValueError:
        return jsonify({'error': 'invalid_max_durability'}), 400
    max_durability = parse_int(
        max_durability_input,
        definition.max_durability or 1,
        minimum=0,
        maximum=GENERIC_NUMERIC_MAX,
    )
    max_amount = parse_int(data.get('max_amount'), normalized_max_amount(definition), minimum=1, maximum=GENERIC_NUMERIC_MAX)
    is_cloth = str(data.get('is_cloth') or '').strip().lower() in {'1', 'true', 'yes', 'on'}
    bag_width = parse_int(data.get('bag_width'), 0, minimum=0, maximum=GENERIC_NUMERIC_MAX)
    bag_height = parse_int(data.get('bag_height'), 0, minimum=0, maximum=GENERIC_NUMERIC_MAX)
    fast_w = parse_int(data.get('fast_w'), 0, minimum=0, maximum=GENERIC_NUMERIC_MAX)
    fast_h = parse_int(data.get('fast_h'), 0, minimum=0, maximum=GENERIC_NUMERIC_MAX)
    ammo_type_raw = (data.get('ammo_type') or '').strip()
    try:
        armor_ac, armor_weight_class = parse_body_armor_fields(data, definition)
        armor_coverage = parse_armor_coverage(data, definition)
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    armor_class_part = (data.get('armor_class_part') or '').strip()
    armor_class_min = parse_int(data.get('armor_class_min'), definition.armor_class_min or 0, minimum=0, maximum=GENERIC_NUMERIC_MAX)
    armor_class_max = parse_int(data.get('armor_class_max'), definition.armor_class_max or 0, minimum=0, maximum=GENERIC_NUMERIC_MAX)

    if not name:
        return jsonify({'error': 'missing_name'}), 400
    if quality not in QUALITY_LEVELS:
        quality = 'common'
    if type_name == 'cloth':
        is_cloth = True
    if type_name == 'belt':
        is_cloth = True
    if type_name == 'weapon':
        if max_durability_value is None or max_durability_value < 1:
            return jsonify({'error': 'invalid_max_durability'}), 400
    ammo_type = ammo_type_raw or None
    armor_class_part_value = armor_class_part if armor_class_part in {'head', 'shirt', 'pants', 'armor', 'boots'} else None
    if armor_class_part_value and armor_class_max < armor_class_min:
        armor_class_max = armor_class_min
    if type_name not in {'weapon', 'ammo'}:
        ammo_type = None
    if type_name == 'ammo' and not ammo_type:
        return jsonify({'error': 'missing_ammo_type'}), 400

    if new_id != template_id and ItemDefinition.query.get(new_id):
        return jsonify({'error': 'duplicate_id'}), 400

    item_type = get_or_create_item_type(type_name)
    if type_name == 'weapon':
        item_type.stackable = False
        max_amount = 1
    if max_amount > 1:
        item_type.stackable = True
    if item_type.stackable and item_type.has_durability:
        item_type.has_durability = False
    if item_type.stackable:
        if max_amount < 1:
            log_debug('Item template update failed: invalid max amount %s for type %s', max_amount, type_name)
            return jsonify({'error': 'invalid_max_amount'}), 400
        item_type.max_amount = max(item_type.max_amount or 1, max_amount)
        max_durability = None
        max_amount = max_amount
    else:
        if type_name in DURABLE_ITEM_TYPES:
            item_type.has_durability = True
        if item_type.has_durability:
            max_durability = max(max_durability, 1)
        else:
            max_durability = None
        max_amount = 1

    definition.name = name
    definition.description = description
    definition.w = width
    definition.h = height
    definition.weight = weight
    definition.max_durability = max_durability
    definition.max_stack = max_amount
    definition.quality = quality
    definition.grade = grade
    definition.is_cloth = is_cloth
    definition.bag_width = bag_width if is_cloth and bag_width > 0 else None
    definition.bag_height = bag_height if is_cloth and bag_height > 0 else None
    definition.fast_w = fast_w if type_name == 'belt' and fast_w > 0 else None
    definition.fast_h = fast_h if type_name == 'belt' and fast_h > 0 else None
    definition.ammo_type = ammo_type
    definition.armor_coverage = armor_coverage
    definition.armor_ac = armor_ac
    definition.armor_weight_class = armor_weight_class
    definition.armor_class_part = armor_class_part_value
    definition.armor_class_min = armor_class_min if armor_class_part_value else None
    definition.armor_class_max = armor_class_max if armor_class_part_value else None
    definition.item_type = item_type

    old_id = template_id
    if new_id != template_id:
        if not definition.photo_key:
            definition.photo_key = str(old_id)
        definition.id = new_id
        ItemInstance.query.filter_by(template_id=old_id).update(
            {'template_id': new_id},
            synchronize_session=False,
        )

    unplaced_ids = repack_instances_for_definition(definition)
    if unplaced_ids:
        db.session.rollback()
        return jsonify({'error': 'no_space', 'unplaced': unplaced_ids}), 400
    error = apply_item_photo(definition, item_type.id, data)
    if error:
        db.session.rollback()
        return error
    try:
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        if inventory_logger.handlers:
            inventory_logger.error('Item template update failed: %s', exc)
        return jsonify({'error': 'db_error'}), 500

    payload = {
        'ok': True,
        'status': 'ok',
        'template_id': definition.id,
        'unplaced': unplaced_ids,
    }
    if unplaced_ids:
        payload['warning'] = 'unplaced_items'
    return jsonify(payload)


def _handle_giveid_request(lobby_id: int, data: dict, user: User):
    request_id = str(uuid4())
    actor_id = user.id if user else None

    def log_step(text: str, *, level: str = 'info', force: bool = False) -> None:
        log_giveid_step(lobby_id, actor_id, request_id, text, level=level, force=force)

    def abort_with_logs(reason: str, *, status: int, error: str) -> tuple:
        log_step(f'Step 1: definition resolved -> skipped ({reason}).', level='error', force=True)
        log_step(f'Step 2: durability resolved -> skipped ({reason}).', level='error', force=True)
        log_step(f'Step 3: placement attempt -> skipped ({reason}).', level='error', force=True)
        log_step(f'Step 4: rollback reason={reason}.', level='error', force=True)
        return jsonify({'ok': False, 'request_id': request_id, 'error': error}), status

    if not is_master(user, lobby_id):
        return abort_with_logs('forbidden', status=403, error='forbidden')

    definition_id = parse_int(data.get('definition_id'), 0)
    definition_name = (data.get('definition_name') or '').strip()
    target_user_id = parse_int(data.get('target_user_id'), 0)
    amount = parse_int(data.get('amount'), 0, minimum=0)
    if not definition_id or not target_user_id:
        if not definition_id and definition_name:
            pass
        else:
            return abort_with_logs('missing_fields', status=400, error='missing_fields')
    if not target_user_id:
        return abort_with_logs('missing_fields', status=400, error='missing_fields')
    if amount < 1:
        return abort_with_logs('invalid_amount', status=400, error='invalid_amount')

    target_user = User.query.get(target_user_id)
    if not target_user:
        return abort_with_logs('invalid_recipient', status=400, error='invalid_recipient')

    target_membership = LobbyMember.query.filter_by(
        lobby_id=lobby_id,
        user_id=target_user_id,
    ).first()
    if not target_membership:
        return abort_with_logs('invalid_recipient', status=400, error='invalid_recipient')

    definition = None
    if definition_id:
        definition = ItemDefinition.query.get(definition_id)
    elif definition_name:
        definition = (
            ItemDefinition.query
            .filter(func.lower(ItemDefinition.name) == definition_name.lower())
            .order_by(ItemDefinition.id.asc())
            .first()
        )
    if not definition:
        log_step('Step 1: definition resolved -> not found.', level='error', force=True)
        log_step('Step 2: durability resolved -> skipped (definition not found).', level='error', force=True)
        log_step('Step 3: placement attempt -> skipped (definition not found).', level='error', force=True)
        log_step('Step 4: rollback reason=not_found.', level='error', force=True)
        return jsonify({'ok': False, 'request_id': request_id, 'error': 'not_found'}), 404
    if definition.item_type and definition.item_type.name == 'weapon':
        if definition.max_durability is None or definition.max_durability < 1:
            log_step('Step 1: definition resolved -> invalid weapon durability.', level='error', force=True)
            log_step('Step 2: durability resolved -> skipped (invalid definition).', level='error', force=True)
            log_step('Step 3: placement attempt -> skipped (invalid definition).', level='error', force=True)
            log_step('Step 4: rollback reason=invalid_definition.', level='error', force=True)
            return jsonify({'ok': False, 'request_id': request_id, 'error': 'invalid_definition'}), 400
    log_step(
        f'Step 1: definition resolved id={definition.id} name="{definition.name}" '
        f'max_stack={definition.max_stack} max_durability={definition.max_durability}.',
        force=True,
    )

    try:
        durability_current_value = parse_optional_int(data.get('durability_current'))
    except ValueError:
        log_step('Step 2: durability resolved -> invalid input.', level='error', force=True)
        log_step('Step 3: placement attempt -> skipped (invalid durability).', level='error', force=True)
        log_step('Step 4: rollback reason=invalid_durability.', level='error', force=True)
        return jsonify({'ok': False, 'request_id': request_id, 'error': 'invalid_durability'}), 400

    if definition.max_durability is None:
        resolved_durability = None
        log_step('Step 2: durability resolved = null (definition has no durability).', force=True)
    else:
        max_durability = max(definition.max_durability, 0)
        if durability_current_value is None:
            resolved_durability = None
            log_step('Step 2: durability resolved = null (no input provided).', force=True)
        else:
            resolved_durability = min(max(durability_current_value, 0), max_durability)
            log_step(
                f'Step 2: durability resolved = {resolved_durability} (input={durability_current_value}, '
                f'max={max_durability}).',
                force=True,
            )

    resolved_amount = normalize_stack_amount(definition, amount)

    log_step('Step 3: placement attempt started.', force=True)
    temp_instance = PlacementPreview(
        owner_id=target_user_id,
        definition=definition,
    )
    placement = find_preferred_placement(temp_instance, target_user_id)
    if not placement:
        db.session.rollback()
        log_step('Step 4: rollback reason=no_space.', level='error', force=True)
        return jsonify({'ok': False, 'request_id': request_id, 'error': 'no_space'}), 400
    container_id, pos_x, pos_y, rotation = placement
    log_step(
        f'Step 3: placement resolved container={container_id} pos={pos_x},{pos_y} rotated={rotation}.',
        force=True,
    )

    new_instance = ItemInstance(
        lobby_id=lobby_id,
        owner_id=target_user_id,
        definition_id=definition.id,
        container_id=container_id,
        pos_x=pos_x,
        pos_y=pos_y,
        rotated=rotation,
        durability_current=resolved_durability,
        amount=resolved_amount,
        version=1,
    )
    db.session.add(new_instance)

    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        log_step('Step 4: rollback reason=db_error.', level='error', force=True)
        return jsonify({'ok': False, 'request_id': request_id, 'error': 'db_error'}), 500

    log_step(
        f'Step 4: instance created id={new_instance.id} amount={resolved_amount}.',
        level='info',
        force=True,
    )
    return jsonify({
        'ok': True,
        'request_id': request_id,
        'instances': [build_instance_payload(new_instance, user, lobby_id)],
    })


@app.route('/api/lobby/<int:lobby_id>/master/give-id', methods=['POST'])
def give_id(lobby_id: int):
    user = require_user()
    data = request.get_json(silent=True) or {}
    return _handle_giveid_request(lobby_id, data, user)


@app.route('/api/master/issue_by_id', methods=['POST'])
def issue_item_by_id():
    user = require_user()
    data = request.get_json(silent=True) or {}
    lobby_id = parse_int(data.get('lobby_id'), 0)
    if not lobby_id:
        return jsonify({'ok': False, 'error': 'missing_fields'}), 400
    definition_id = data.get('definition_id')
    if definition_id is None:
        data['definition_id'] = data.get('template_id')
    return _handle_giveid_request(lobby_id, data, user)


@app.route('/api/master/item_template/<int:template_id>/image', methods=['GET', 'POST'])
def update_item_template_image(template_id: int):
    user = require_user()
    data = request.args if request.method == 'GET' else request.form
    if not is_master(user, parse_int(data.get('lobby_id'), 0)):
        return jsonify(error='forbidden'), 403
    definition = ItemDefinition.query.filter_by(id=template_id).first_or_404()
    if request.method == 'GET':
        return serve_item_photo(definition)
    if 'show_icon' not in data and 'image' not in request.files:
        return jsonify(error='missing_image'), 400
    error = apply_item_photo(definition, definition.type_id, data)
    if error:
        db.session.rollback()
        return error
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify(error='db_error'), 500
    return jsonify(ok=True, show_icon=definition.show_icon)


mirror_avatar = register_drive(app, current_user, User, ItemDefinition, ItemType,
                               normalize_static_path, ADMIN_PANEL_UNLOCK_SESSION_KEY)

from skill_import import register as register_skill_import
register_skill_import(app, globals())


if __name__ == '__main__':
    with app.app_context():
        cleanup_starter_kit()
    app.run(debug=False, use_reloader=False)
