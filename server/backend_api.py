from flask import Flask, request, jsonify
from flask_cors import CORS
import sqlite3
import json
from datetime import datetime, timedelta
from enum import Enum
import math
import os
import re

def load_config():
    config_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'config', 'config.json')
    if os.path.exists(config_path):
        with open(config_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {
        'server': {'port': 5000, 'host': '0.0.0.0', 'debug': True},
        'obsidian': {'vault_path': 'src/notes/vault', 'notes_directory': 'src/notes/vault'},
        'api': {'openai_api_key': '', 'claude_api_key': ''},
        'database': {'task_db_path': 'data/task_publisher.db'}
    }

CONFIG = load_config()

_STATIC_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'static')
app = Flask(__name__, static_folder=_STATIC_DIR, static_url_path='/static')
CORS(app)

DATA_DIR = "data"
DB_PATH = CONFIG['database']['task_db_path']
NOTES_DIR = CONFIG['obsidian']['notes_directory']

# ---------------------------------------------------------------------------
# AR03-ROUTE-G03（#59-b）：已迁走的域 —— 由 **真 Blueprint** 提供路由。
#
# 配置域（3 条）与提示词域（5 条）的业务实现已经下沉到
# ``server/services/{config,prompts}.py``；legacy 模块入口 **不再** 持有
# 自己的实现，只 **注册** 同一个 Blueprint ⇒ 业务逻辑仍然只有 **一个**
# 事实源（单一路由提供者）。
#
# 为什么要「注册」而不是「删掉就算」：``python server/backend_api.py`` 仍是
# 受支持的入口，它的路由集必须与 ``create_app()`` **完全一致**
# （``tests/characterize/test_legacy_route_full_parity.py``）。
#
# ⚠️ ``server.blueprints.*`` 是 **包内绝对导入** ⇒ 以脚本方式运行
# （``python server/backend_api.py``）时，Python 只把 ``server/`` 放进
# ``sys.path``，**项目根不在** ⇒ ``import server.blueprints`` 会
# ``ModuleNotFoundError``。必须先显式把项目根加进 ``sys.path``。
import sys as _sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in _sys.path:
    _sys.path.insert(0, _PROJECT_ROOT)

from server.blueprints.config_bp import config_bp as _config_bp
from server.blueprints.prompts_bp import prompts_bp as _prompts_bp
from server.blueprints.discard_bp import discard_bp as _discard_bp
from server.blueprints.agent_bp import agent_bp as _agent_bp
# AR03-ROUTE-G03（#59-b）B-b-4：任务域（``/api/tasks*`` + ``/api/dependencies``）
# 也归 **真 Blueprint** 所有 —— ``tasks_bp`` 自 Phase 1 起就是独立实现
# （不依赖 legacy 的 ``Task`` 类 / 全局函数），故 legacy 入口 **不再**
# 持有任务域的任何视图函数。
from server.blueprints.tasks_bp import tasks_bp as _tasks_bp
from server.blueprints.health_bp import health_bp as _health_bp
from server.blueprints.gacha_bp import gacha_bp as _gacha_bp
from server.blueprints.knowledge_bp import knowledge_bp as _knowledge_bp
from server.blueprints.tags_bp import tags_bp as _tags_bp
from server.blueprints.schedule_bp import schedule_bp as _schedule_bp
from server.blueprints.state_bp import state_bp as _state_bp
from server.blueprints.feedback_bp import feedback_bp as _feedback_bp
from server.blueprints.timer_bp import timer_bp as _timer_bp
from server.blueprints.index_bp import index_bp as _index_bp
from server.blueprints.agent_policy_bp import agent_policy_bp as _agent_policy_bp

# 让 Blueprint 读到与 legacy 相同的配置子对象（否则 ``GET /api/config``
# 会自己再去读 ``config/config.json``）。
for _section in ('server', 'obsidian', 'api', 'database'):
    _value = CONFIG.get(_section)
    if isinstance(_value, dict):
        app.config[_section] = dict(_value)

app.register_blueprint(_config_bp)
app.register_blueprint(_prompts_bp)
app.register_blueprint(_discard_bp)
app.register_blueprint(_agent_bp)
app.register_blueprint(_tasks_bp)
app.config["_project_root"] = _PROJECT_ROOT
app.register_blueprint(_health_bp)
app.register_blueprint(_gacha_bp)
app.config["_notes_dir"] = NOTES_DIR
app.register_blueprint(_knowledge_bp)
app.register_blueprint(_tags_bp)
app.register_blueprint(_schedule_bp)
app.register_blueprint(_state_bp)
app.register_blueprint(_feedback_bp)
app.register_blueprint(_timer_bp)
app.register_blueprint(_index_bp)
app.register_blueprint(_agent_policy_bp)
del _gacha_bp, _health_bp, _config_bp, _prompts_bp, _discard_bp, _agent_bp, _tasks_bp, _knowledge_bp, _tags_bp, _schedule_bp, _state_bp, _feedback_bp, _timer_bp, _index_bp, _agent_policy_bp, _section, _value

# 向后兼容再导出：``server/utils/wiki_link.py`` 仍按历史约定
# ``from server.backend_api import _extract_links_from_content`` 取实现；
# ``server/utils/energy_calc.py`` 同理会取 ``calculate_state_scores``。
# 真正的实现现在只在 ``server/services/`` 一处。
from server.services.knowledge import (  # noqa: E402,F401
    _extract_links_from_content,
    _resolve_md_link,
)
from server.services.state import (  # noqa: E402,F401
    ASSESSMENT_QUESTIONS,
    calculate_state_scores,
)

# Service 层（``server/repositories/db.py``）按 **app 作用域** 解析 DB 路径
# ⇒ legacy 入口也必须把 DB 路径登记到 **自己的** app 对象上，否则走
# ``service_transaction`` 的只读 Service（``GET /api/export``）会失败。
#
# ⚠️ 这里 **直接** 写 app 对象（而不是调用 ``init_extensions``）：
# ``init_extensions`` 会更新进程级兜底 ``_LAST_DB_PATH`` ⇒ legacy 单体的
# 导入会 **污染** Factory 的兜底路径。权威存储是 app 对象，legacy 只写
# 自己的那一份。
_LEGACY_DB_PATH = os.path.abspath(DB_PATH)
app.extensions.setdefault("sal", {})
app.extensions["sal"]["db_path"] = _LEGACY_DB_PATH
app.config["_db_path"] = _LEGACY_DB_PATH
del _LEGACY_DB_PATH

class TaskCategory(Enum):
    DAILY = "daily"
    WEEKLY = "weekly"
    FLEXIBLE_DDL = "flexible_ddl"
    ACCUMULATION = "accumulation"

class RepeatType(Enum):
    NONE = "none"
    SINGLE = "single"
    DAILY = "daily"
    WEEKLY = "weekly"
    ACCUMULATION = "accumulation"

class TaskProfile(Enum):
    DAILY_HABIT = "daily_habit"
    WEEKLY_ROUTINE = "weekly_routine"
    DEADLINE_FLEXIBLE = "deadline_flexible"
    DEADLINE_PROGRESSIVE = "deadline_progressive"

class Resistance(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"

class EnergyRequired(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"

class Task:
    def __init__(self, id=None, name="", category="daily", description=None,
                 estimated_time=30, preferred_time=None, deadline=None,
                 resistance="medium", energy_required="medium", rarity="common",
                 priority=5, success_rate=0.0, refusal_count=0, is_daily=False,
                 task_type="other", repeat_type="none", task_profile="deadline_flexible",
                 parent_task_id=None, group_id=None, last_completed_at=None,
                 next_available_at=None, last_drawn_at=None, draw_count_today=0,
                 min_push_time="20:00", in_discard_pile=False, completed_count=0,
                 tags=None, completed=False, difficulty=None, created_at=None,
                 updated_at=None, prerequisite_ids=None, is_unlocked=True,
                 linked_note_path=None):
        self.id = id
        self.name = name
        self.category = category
        self.description = description
        self.estimated_time = estimated_time
        self.preferred_time = preferred_time
        self.deadline = deadline
        self.resistance = resistance
        self.energy_required = energy_required
        self.rarity = rarity
        self.priority = priority
        self.success_rate = success_rate
        self.refusal_count = refusal_count
        self.is_daily = is_daily
        self.task_type = task_type
        self.repeat_type = repeat_type
        self.task_profile = task_profile
        self.parent_task_id = parent_task_id
        self.group_id = group_id
        self.last_completed_at = last_completed_at
        self.next_available_at = next_available_at
        self.last_drawn_at = last_drawn_at
        self.draw_count_today = draw_count_today
        self.min_push_time = min_push_time
        self.in_discard_pile = in_discard_pile
        self.completed_count = completed_count
        self.tags = tags or []
        self.completed = completed
        self.difficulty = difficulty
        self.created_at = created_at or datetime.now().isoformat()
        self.updated_at = updated_at or datetime.now().isoformat()
        self.prerequisite_ids = prerequisite_ids or []
        self.is_unlocked = is_unlocked
        self.linked_note_path = linked_note_path

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "description": self.description,
            "estimated_time": self.estimated_time,
            "preferred_time": self.preferred_time,
            "deadline": self.deadline,
            "resistance": self.resistance,
            "energy_required": self.energy_required,
            "rarity": self.rarity,
            "priority": self.priority,
            "success_rate": self.success_rate,
            "refusal_count": self.refusal_count,
            "is_daily": self.is_daily,
            "task_type": self.task_type,
            "repeat_type": self.repeat_type,
            "task_profile": self.task_profile,
            "parent_task_id": self.parent_task_id,
            "group_id": self.group_id,
            "last_completed_at": self.last_completed_at,
            "next_available_at": self.next_available_at,
            "last_drawn_at": self.last_drawn_at,
            "draw_count_today": self.draw_count_today,
            "min_push_time": self.min_push_time,
            "in_discard_pile": self.in_discard_pile,
            "completed_count": self.completed_count,
            "tags": self.tags,
            "completed": self.completed,
            "difficulty": self.difficulty,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "prerequisite_ids": self.prerequisite_ids,
            "is_unlocked": self.is_unlocked,
            "linked_note_path": self.linked_note_path
        }

    @classmethod
    def from_dict(cls, data):
        return cls(
            id=data.get("id"),
            name=data.get("name", ""),
            category=data.get("category", "daily"),
            description=data.get("description"),
            estimated_time=data.get("estimated_time", 30),
            preferred_time=data.get("preferred_time"),
            deadline=data.get("deadline"),
            resistance=data.get("resistance", "medium"),
            energy_required=data.get("energy_required", "medium"),
            rarity=data.get("rarity", "common"),
            priority=data.get("priority", 5),
            success_rate=data.get("success_rate", 0.0),
            refusal_count=data.get("refusal_count", 0),
            is_daily=data.get("is_daily", False),
            task_type=data.get("task_type", "other"),
            repeat_type=data.get("repeat_type", "none"),
            task_profile=data.get("task_profile", "deadline_flexible"),
            parent_task_id=data.get("parent_task_id"),
            group_id=data.get("group_id"),
            last_completed_at=data.get("last_completed_at"),
            next_available_at=data.get("next_available_at"),
            last_drawn_at=data.get("last_drawn_at"),
            draw_count_today=data.get("draw_count_today", 0),
            min_push_time=data.get("min_push_time", "20:00"),
            in_discard_pile=data.get("in_discard_pile", False),
            completed_count=data.get("completed_count", 0),
            tags=data.get("tags", []),
            completed=data.get("completed", False),
            difficulty=data.get("difficulty"),
            created_at=data.get("created_at"),
            updated_at=data.get("updated_at"),
            prerequisite_ids=data.get("prerequisite_ids", []),
            is_unlocked=data.get("is_unlocked", True)
        )

    @classmethod
    def from_row(cls, row):
        def safe_get(row, key, default=None):
            try:
                value = row[key]
                return value if value is not None else default
            except (KeyError, IndexError):
                return default

        prereq_raw = safe_get(row, "prerequisite_ids")
        prereq_ids = []
        if prereq_raw:
            try:
                prereq_ids = json.loads(prereq_raw)
            except:
                pass

        return cls(
            id=safe_get(row, "id"),
            name=safe_get(row, "name", ""),
            category=safe_get(row, "category", "other"),
            description=safe_get(row, "description", ""),
            estimated_time=safe_get(row, "estimated_time", 30),
            preferred_time=safe_get(row, "preferred_time"),
            deadline=safe_get(row, "deadline"),
            resistance=safe_get(row, "resistance", "medium"),
            energy_required=safe_get(row, "energy_required", "medium"),
            rarity=safe_get(row, "rarity", "common"),
            priority=safe_get(row, "priority", 5),
            success_rate=safe_get(row, "success_rate", 0.0),
            refusal_count=safe_get(row, "refusal_count", 0),
            is_daily=bool(safe_get(row, "is_daily", False)),
            task_type=safe_get(row, "task_type", "other"),
            repeat_type=safe_get(row, "repeat_type", "none"),
            task_profile=safe_get(row, "task_profile", "deadline_flexible"),
            parent_task_id=safe_get(row, "parent_task_id"),
            group_id=safe_get(row, "group_id"),
            last_completed_at=safe_get(row, "last_completed_at"),
            next_available_at=safe_get(row, "next_available_at"),
            last_drawn_at=safe_get(row, "last_drawn_at"),
            draw_count_today=safe_get(row, "draw_count_today", 0),
            min_push_time=safe_get(row, "min_push_time", "20:00"),
            in_discard_pile=bool(safe_get(row, "in_discard_pile", False)),
            completed_count=safe_get(row, "completed_count", 0),
            tags=safe_get(row, "tags", []),
            completed=bool(safe_get(row, "completed", False)),
            difficulty=safe_get(row, "difficulty"),
            created_at=safe_get(row, "created_at"),
            updated_at=safe_get(row, "updated_at"),
            prerequisite_ids=prereq_ids,
            is_unlocked=bool(safe_get(row, "is_unlocked", True)),
            linked_note_path=safe_get(row, "linked_note_path")
        )

SQLITE_BUSY_TIMEOUT_MS = 30_000


def get_db_connection():
    conn = sqlite3.connect(DB_PATH, timeout=SQLITE_BUSY_TIMEOUT_MS / 1000)
    conn.execute(f'PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS}')
    conn.row_factory = sqlite3.Row
    return conn

# ========== 标签查询（批处理） ==========

def get_task_tags(conn, task_id):
    cursor = conn.cursor()
    cursor.execute('''SELECT t.name FROM tags t JOIN task_tags tt ON t.id=tt.tag_id WHERE tt.task_id=?''', (task_id,))
    return [row['name'] for row in cursor.fetchall()]

def get_all_tags_for_tasks(conn, task_ids):
    """批量获取标签：一次查询替代 N 次单独查询"""
    if not task_ids:
        return {}
    placeholders = ','.join('?' * len(task_ids))
    cursor = conn.cursor()
    cursor.execute(f'''SELECT tt.task_id, t.name FROM task_tags tt JOIN tags t ON t.id=tt.tag_id WHERE tt.task_id IN ({placeholders})''', task_ids)
    result = {tid: [] for tid in task_ids}
    for row in cursor.fetchall():
        result[row['task_id']].append(row['name'])
    return result

def _attach_tags(conn, tasks):
    """为任务列表批量附加标签（单次查询）"""
    if not tasks:
        return
    ids = [t.id if hasattr(t, 'id') else t['id'] for t in tasks]
    tag_map = get_all_tags_for_tasks(conn, ids)
    for t in tasks:
        tid = t.id if hasattr(t, 'id') else t['id']
        if hasattr(t, 'tags'):
            t.tags = tag_map.get(tid, [])
        else:
            t['tags'] = tag_map.get(tid, [])

# ========== 数据库索引 ==========

def ensure_indexes(conn):
    """薄转发壳 —— 索引的唯一权威在 ``server.schema.tasks``。

    AR03-SCHEMA-G01 / Issue #58 + #62：本函数 **不再持有 DDL**。
    """
    from server.schema import tasks as _schema_tasks

    _schema_tasks.ensure_indexes(conn)

def get_all_tasks(include_completed=False, unlocked_only=False):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        conditions = []
        if not include_completed:
            conditions.append('completed = 0')
        if unlocked_only:
            conditions.append('(is_unlocked = 1 OR is_unlocked IS NULL)')
        where = 'WHERE ' + ' AND '.join(conditions) if conditions else ''
        cursor.execute(f'SELECT * FROM tasks {where} ORDER BY created_at DESC')
        rows = cursor.fetchall()
        tasks = [Task.from_row(row) for row in rows]
        _attach_tags(conn, tasks)
        return tasks
    finally:
        conn.close()

def get_task_by_id(task_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute('SELECT * FROM tasks WHERE id = ?', (task_id,))
        row = cursor.fetchone()
        if row:
            task = Task.from_row(row)
            task.tags = get_task_tags(conn, task_id)
            return task
        return None
    finally:
        conn.close()

def add_task(task):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        now = datetime.now().isoformat()
        prereq_ids = normalize_prereq_ids(task.prerequisite_ids)
        task.prerequisite_ids = prereq_ids
        prereq_json = json.dumps(prereq_ids)
        is_unlocked = compute_is_unlocked(conn, prereq_ids)

        from server.repositories import task_repo

        task_id = task_repo.insert_task_row(
            conn,
            name=task.name,
            category=task.category,
            task_type="normal",
            description=task.description,
            estimated_time=task.estimated_time,
            preferred_time=task.preferred_time,
            deadline=task.deadline,
            resistance=task.resistance,
            energy_required=task.energy_required,
            rarity=task.rarity,
            priority=task.priority,
            is_daily=int(task.is_daily),
            repeat_type=task.repeat_type,
            created_at=now,
            updated_at=now,
            prerequisite_ids_json=prereq_json,
            is_unlocked=is_unlocked,
            linked_note_path=task.linked_note_path,
        )

        if task.tags:
            set_task_tags(conn, task_id, task.tags)

        sync_prerequisite_deps(conn, task_id, prereq_ids)
        conn.commit()
        return task_id
    finally:
        conn.close()

def update_task(task):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        prereq_ids = normalize_prereq_ids(task.prerequisite_ids)
        task.prerequisite_ids = prereq_ids
        is_unlocked = compute_is_unlocked(conn, prereq_ids)
        cursor.execute('''
            UPDATE tasks
            SET name=?, category=?, task_type=?, description=?, estimated_time=?,
                preferred_time=?, deadline=?, resistance=?, energy_required=?,
                rarity=?, priority=?, success_rate=?, refusal_count=?,
                is_daily=?, completed=?, repeat_type=?, task_profile=?,
                parent_task_id=?, group_id=?, min_push_time=?, difficulty=?,
                prerequisite_ids=?, is_unlocked=?,
                linked_note_path=?,
                updated_at=CURRENT_TIMESTAMP
            WHERE id = ?
        ''', (
            task.name,
            task.category,
            task.task_type,
            task.description,
            task.estimated_time,
            task.preferred_time,
            task.deadline,
            task.resistance,
            task.energy_required,
            task.rarity,
            task.priority,
            task.success_rate,
            task.refusal_count,
            task.is_daily,
            task.completed,
            task.repeat_type,
            task.task_profile,
            task.parent_task_id,
            task.group_id,
            task.min_push_time,
            task.difficulty,
            json.dumps(prereq_ids),
            int(is_unlocked),
            task.linked_note_path,
            task.id
        ))
        conn.commit()

        if task.tags:
            set_task_tags(conn, task.id, task.tags)

        sync_prerequisite_deps(conn, task.id, prereq_ids)
        conn.commit()
    finally:
        conn.close()

def set_task_tags(conn, task_id, tag_names):
    cursor = conn.cursor()
    cursor.execute('DELETE FROM task_tags WHERE task_id = ?', (task_id,))

    for tag_name in tag_names:
        tag_name = tag_name.strip()
        if not tag_name:
            continue

        cursor.execute('INSERT OR IGNORE INTO tags (name) VALUES (?)', (tag_name,))
        cursor.execute('SELECT id FROM tags WHERE name = ?', (tag_name,))
        tag_row = cursor.fetchone()
        if tag_row:
            cursor.execute(
                'INSERT OR IGNORE INTO task_tags (task_id, tag_id) VALUES (?, ?)',
                (task_id, tag_row['id'])
            )
    conn.commit()

# ========== 依赖机制核心 ==========

def normalize_prereq_ids(prereq_ids):
    """将前置依赖规范化为去重后的整数列表"""
    if not prereq_ids:
        return []
    result = []
    seen = set()
    for raw in prereq_ids:
        try:
            pid = int(raw)
        except (TypeError, ValueError):
            continue
        if pid <= 0 or pid in seen:
            continue
        seen.add(pid)
        result.append(pid)
    return result

def get_task_prereq_ids(conn, task_id, override_prereqs=None):
    """读取任务的前置依赖 ID 列表（优先 override）"""
    if override_prereqs is not None:
        return normalize_prereq_ids(override_prereqs)
    cursor = conn.cursor()
    cursor.execute('SELECT prerequisite_ids FROM tasks WHERE id = ?', (task_id,))
    row = cursor.fetchone()
    if not row:
        return []
    try:
        return normalize_prereq_ids(json.loads(row['prerequisite_ids'] or '[]'))
    except (json.JSONDecodeError, TypeError):
        return []

def compute_is_unlocked(conn, prereq_ids):
    """所有前置任务均已完成时返回 1，否则 0"""
    prereq_ids = normalize_prereq_ids(prereq_ids)
    if not prereq_ids:
        return 1
    cursor = conn.cursor()
    placeholders = ','.join('?' * len(prereq_ids))
    cursor.execute(
        f'SELECT id, completed FROM tasks WHERE id IN ({placeholders})',
        prereq_ids
    )
    status = {r['id']: bool(r['completed']) for r in cursor.fetchall()}
    if len(status) != len(prereq_ids):
        return 0
    return 1 if all(status.get(pid) for pid in prereq_ids) else 0

def sync_prerequisite_deps(conn, task_id, prereq_ids):
    """同步 task_dependencies 表（规范存储）和 tasks.prerequisite_ids（展示缓存）"""
    cursor = conn.cursor()
    cursor.execute('DELETE FROM task_dependencies WHERE task_id = ?', (task_id,))
    for pid in normalize_prereq_ids(prereq_ids):
        cursor.execute(
            'INSERT OR IGNORE INTO task_dependencies (task_id, depends_on_task_id) VALUES (?,?)',
            (task_id, pid)
        )

def detect_cycle(conn, task_id, new_prereq_ids):
    """检测循环依赖：更新时若从前置任务可到达当前任务，则形成环"""
    new_prereq_ids = normalize_prereq_ids(new_prereq_ids)
    if not new_prereq_ids:
        return None
    if task_id is not None and task_id in new_prereq_ids:
        return [task_id, task_id]
    if task_id is None:
        return None

    def can_reach(start_id, target_id):
        stack = [start_id]
        visited = set()
        while stack:
            node = stack.pop()
            if node == target_id:
                return True
            if node in visited:
                continue
            visited.add(node)
            prereqs = get_task_prereq_ids(
                conn, node,
                override_prereqs=new_prereq_ids if node == task_id else None
            )
            for pid in prereqs:
                if pid not in visited:
                    stack.append(pid)
        return False

    for pid in new_prereq_ids:
        if can_reach(pid, task_id):
            return [task_id, pid]
    return None

def validate_prerequisites(conn, prereq_ids, task_id=None):
    """验证前置任务 ID 合法（存在、非自依赖）"""
    prereq_ids = normalize_prereq_ids(prereq_ids)
    if not prereq_ids:
        return None
    if task_id is not None and task_id in prereq_ids:
        return '任务不能依赖自身'
    cursor = conn.cursor()
    for pid in prereq_ids:
        cursor.execute('SELECT id, name FROM tasks WHERE id = ?', (pid,))
        row = cursor.fetchone()
        if not row:
            return f'前置任务 ID={pid} 不存在'
    return None

def recompute_task_unlock(conn, task_id):
    """根据前置完成状态重算单任务 is_unlocked"""
    prereqs = get_task_prereq_ids(conn, task_id)
    unlocked = compute_is_unlocked(conn, prereqs)
    conn.execute(
        'UPDATE tasks SET is_unlocked = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?',
        (unlocked, task_id)
    )

def sync_all_unlock_states(conn):
    """启动时幂等同步所有未完成任务解锁状态"""
    cur = conn.cursor()
    cur.execute('SELECT id FROM tasks WHERE completed = 0')
    for row in cur.fetchall():
        recompute_task_unlock(conn, row['id'])
    conn.commit()

def get_task_dependents(conn, task_id):
    """返回依赖此任务的其他任务（未删除）"""
    cursor = conn.cursor()
    cursor.execute(
        'SELECT DISTINCT t.id, t.name FROM task_dependencies td '
        'JOIN tasks t ON td.task_id = t.id '
        'WHERE td.depends_on_task_id = ?',
        (task_id,)
    )
    deps = [dict(r) for r in cursor.fetchall()]
    cursor.execute('SELECT id, name, prerequisite_ids FROM tasks WHERE prerequisite_ids IS NOT NULL')
    seen = {d['id'] for d in deps}
    for row in cursor.fetchall():
        try:
            prereqs = json.loads(row['prerequisite_ids'] or '[]')
        except (json.JSONDecodeError, TypeError):
            prereqs = []
        if task_id in prereqs and row['id'] not in seen:
            deps.append({'id': row['id'], 'name': row['name']})
            seen.add(row['id'])
    return deps

def ensure_task_dependency_schema(conn):
    """薄转发壳 —— 任务域 Schema 的唯一权威在 ``server.schema.tasks``。

    AR03-SCHEMA-G01 / Issue #58 + #62：本函数 **不再持有 DDL**。
    """
    from server.schema import tasks as _schema_tasks

    _schema_tasks.ensure_schema(conn)

def ensure_schedule_schema(conn):
    """薄转发壳 —— 日程域 Schema 的唯一权威在 ``server.schema.state``。

    AR03-SCHEMA-G01 / Issue #58 + #62：本函数 **不再持有 DDL**。
    """
    from server.schema import state as _schema_state

    _schema_state.ensure_schedule_schema(conn)

def _ensure_table_columns(cur, table, columns):
    """薄转发壳 —— 幂等补列的唯一权威在各域模块内部。

    AR03-SCHEMA-G01 / Issue #58 + #62：本函数 **不再持有 DDL**。
    保留函数名与签名以兼容既有调用方。
    """
    from server.schema.state import _ensure_table_columns as _impl

    _impl(cur, table, columns)

def ensure_timer_schema(conn):
    """薄转发壳 —— 计时器域 Schema 的唯一权威在 ``server.schema.timer``。

    AR03-SCHEMA-G01 / Issue #58 + #62：本函数 **不再持有 DDL**。
    """
    from server.schema import timer as _schema_timer

    _schema_timer.ensure_schema(conn)

# AR03-FE-P0：反馈域的**取值域常量**的唯一权威在 ``server.services.feedback``。
#
# 此前本文件另持一份**逐字副本**（"双事实源"）。两份副本一旦只改一处，
# 两条启动路径（factory ``run_app.py`` → ``create_app()`` 与 legacy
# ``python server/backend_api.py``）就会**行为分叉**。
#
# 现在改为**导入**权威定义 —— 与本文件既有的"薄转发壳"范式一致
# （见 ensure_task_feedback_events_schema → server.schema.feedback、
# insert_task_feedback_event → server.repositories.feedback_repo）。
#
# 注意：``backend_api.py`` 可作为脚本独立运行（``python server/backend_api.py``），
# 此时仓库根目录不一定在 sys.path 上。为保证该入口仍可用，导入失败时
# **退回到本文件内的字面量副本**（内容与权威定义逐字相同），绝不因导入
# 失败而让 legacy 入口无法启动。
try:
    from server.services.feedback import (
        TASK_FEEDBACK_EVENT_TYPES,
        TASK_FEEDBACK_REASON_CATEGORIES,
    )
except ImportError:  # pragma: no cover - legacy 独立入口的兜底
    TASK_FEEDBACK_EVENT_TYPES = frozenset({
        'skip_task', 'finish_early', 'finish_on_time',
        'timer_timeout_unfinished', 'abandon_task',
        'card_drawn', 'card_shown', 'card_replaced',
        'help_me_choose', 'accept_task',
    })
    TASK_FEEDBACK_REASON_CATEGORIES = frozenset({
        'state_issue', 'task_definition_issue', 'time_estimation_issue',
        'ability_issue', 'external_interrupt', 'priority_issue', 'other',
    })

def ensure_task_feedback_events_schema(conn):
    """薄转发壳 —— 反馈域 Schema 的唯一权威在 ``server.schema.feedback``。

    AR03-SCHEMA-G01 / Issue #58 + #62：本函数 **不再持有 DDL**。
    """
    from server.schema import feedback as _schema_feedback

    _schema_feedback.ensure_schema(conn)

def insert_task_feedback_event(data):
    """薄转发壳 —— 写入 ``task_feedback_events`` 的唯一实现在
    ``server.repositories.feedback_repo``。

    AR03-SCHEMA-G01 / Issue #58 + #62：本函数 **不再持有 DML**。
    """
    conn = get_db_connection()
    try:
        from server.repositories import feedback_repo

        return feedback_repo.insert_event(conn, data)
    finally:
        conn.close()

def ensure_assessment_schema(conn):
    """薄转发壳 —— 状态域 Schema 的唯一权威在 ``server.schema.state``。

    AR03-SCHEMA-G01 / Issue #58 + #62：本函数 **不再持有 DDL**。
    """
    from server.schema import state as _schema_state

    _schema_state.ensure_assessment_schema(conn)

def ensure_daily_state_schema(conn):
    """薄转发壳 —— 状态域 Schema 的唯一权威在 ``server.schema.state``。

    AR03-SCHEMA-G01 / Issue #58 + #62：本函数 **不再持有 DDL**。
    """
    from server.schema import state as _schema_state

    _schema_state.ensure_daily_state_schema(conn)

def migrate_legacy_schedule_tables(conn):
    """薄转发壳 —— legacy 日程迁移的唯一实现在 ``server.schema.state``。

    AR03-SCHEMA-G01 / Issue #58 + #62：本函数 **不再持有 DDL/DML**。
    """
    from server.schema import state as _schema_state

    _schema_state._migrate_legacy_schedule_tables(conn)

def delete_task(task_id):
    """删除任务并清理所有依赖引用"""
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        # 1. 用 task_dependencies 索引查找所有依赖此任务的下游（避免全表扫描JSON）
        cursor.execute('SELECT task_id FROM task_dependencies WHERE depends_on_task_id = ?', (task_id,))
        dependent_ids = [r['task_id'] for r in cursor.fetchall()]

        for dep_id in dependent_ids:
            cursor.execute('SELECT prerequisite_ids FROM tasks WHERE id = ?', (dep_id,))
            row = cursor.fetchone()
            if not row:
                continue
            try:
                prereqs = normalize_prereq_ids(json.loads(row['prerequisite_ids'] or '[]'))
                if task_id in prereqs:
                    prereqs = [p for p in prereqs if p != task_id]
                cursor.execute(
                    'UPDATE tasks SET prerequisite_ids=? WHERE id=?',
                    (json.dumps(prereqs), dep_id)
                )
                cursor.execute(
                    'DELETE FROM task_dependencies WHERE task_id=? AND depends_on_task_id=?',
                    (dep_id, task_id)
                )
                recompute_task_unlock(conn, dep_id)
            except (json.JSONDecodeError, TypeError):
                pass

        # 补充：扫描 JSON 字段中引用此任务的下游
        cursor.execute('SELECT id, prerequisite_ids FROM tasks WHERE prerequisite_ids IS NOT NULL')
        for row in cursor.fetchall():
            try:
                prereqs = normalize_prereq_ids(json.loads(row['prerequisite_ids'] or '[]'))
            except (json.JSONDecodeError, TypeError):
                continue
            if task_id in prereqs and row['id'] not in dependent_ids:
                prereqs = [p for p in prereqs if p != task_id]
                cursor.execute(
                    'UPDATE tasks SET prerequisite_ids=? WHERE id=?',
                    (json.dumps(prereqs), row['id'])
                )
                cursor.execute(
                    'DELETE FROM task_dependencies WHERE task_id=? AND depends_on_task_id=?',
                    (row['id'], task_id)
                )
                recompute_task_unlock(conn, row['id'])

        # 2. 删除任务本身的依赖记录
        cursor.execute('DELETE FROM task_dependencies WHERE task_id = ? OR depends_on_task_id = ?', (task_id, task_id))

        # 3. 删除任务
        cursor.execute('DELETE FROM tasks WHERE id = ?', (task_id,))
        conn.commit()
    finally:
        conn.close()

def _complete_task(task_id, update_rate=True):
    """统一完成/跳过逻辑"""
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute('UPDATE tasks SET completed = 1, updated_at = CURRENT_TIMESTAMP WHERE id = ?', (task_id,))
        if update_rate:
            cursor.execute('SELECT success_rate FROM tasks WHERE id = ?', (task_id,))
            row = cursor.fetchone()
            if row:
                cursor.execute('UPDATE tasks SET success_rate = ? WHERE id = ?',
                               (min(1.0, row['success_rate'] + 0.1), task_id))
        conn.commit()
        return chain_unlock(conn, task_id)
    finally:
        conn.close()

def chain_unlock(conn, task_id):
    """级联解锁: 完成task_id后, 递归解锁所有依赖已全满足的下游任务"""
    unlocked_names = []
    cursor = conn.cursor()
    cursor.execute('''SELECT td.task_id as dependent_id, t.name as dependent_name, t.prerequisite_ids
                       FROM task_dependencies td
                       JOIN tasks t ON td.task_id = t.id
                       WHERE td.depends_on_task_id = ? AND t.completed = 0 AND t.is_unlocked = 0
                    ''', (task_id,))
    dependent_rows = cursor.fetchall()

    # 批量预取所有前置任务的完成状态
    all_prereq_ids = set()
    for dep in dependent_rows:
        try:
            for pid in json.loads(dep['prerequisite_ids'] or '[]'):
                all_prereq_ids.add(pid)
        except:
            pass

    prereq_status = {}
    if all_prereq_ids:
        placeholders = ','.join('?' * len(all_prereq_ids))
        cursor.execute(f'SELECT id, completed FROM tasks WHERE id IN ({placeholders})', list(all_prereq_ids))
        for r in cursor.fetchall():
            prereq_status[r['id']] = bool(r['completed'])

    for dep in dependent_rows:
        dep_id = dep['dependent_id']
        try:
            prereqs = json.loads(dep['prerequisite_ids'] or '[]')
        except:
            prereqs = []
        if all(prereq_status.get(pid, False) for pid in prereqs):
            cursor.execute('UPDATE tasks SET is_unlocked = 1, updated_at = CURRENT_TIMESTAMP WHERE id = ?', (dep_id,))
            conn.commit()
            unlocked_names.append(dep['dependent_name'])
            unlocked_names.extend(chain_unlock(conn, dep_id))

    return unlocked_names

# ============================================================================
# AR03-ROUTE-G03（#59-b）B-b-4：任务域路由已退役。
#
# ``GET/POST /api/tasks``、``GET/PUT/DELETE /api/tasks/<id>``、
# ``GET /api/tasks/<id>/dependents``、``POST /api/tasks/<id>/{complete,skip,refuse}``、
# ``GET /api/dependencies`` —— 共 **10** 条路由，全部由
# ``server/blueprints/tasks_bp.py`` 提供（legacy 入口在模块顶部
# ``app.register_blueprint(_tasks_bp)`` 注册 **同一个** Blueprint 实例）。
#
# ⇒ 任务域在 **两个入口**下都只有 **一个** HTTP 事实源
# （``tests/characterize/test_legacy_route_full_parity.py`` 锁定）。
#
# ============================================================================

# AR03-ROUTE-G03（#59-b，批次 B-b-2）：弃牌域的 3 条路由已迁到
# ``server/blueprints/discard_bp.py``（业务逻辑在
# ``server/services/discard.py``）⇒ legacy 单体 **不再** 持有这三条路由
# （单一路由提供者）。
#
# AR03-ROUTE-G03（#59-b）：``GET /api/config`` / ``POST /api/config/save`` /
# ``GET /api/export`` / 5 条提示词路由 已迁到
# ``server/blueprints/config_bp.py`` 与 ``server/blueprints/prompts_bp.py``
# （业务逻辑在 ``server/services/config.py`` / ``server/services/prompts.py``）。
#
# legacy 模块入口 **不持有** 自己的实现，只 **注册** 同一个 Blueprint
# ⇒ 业务逻辑仍然只有 **一个** 事实源（单一路由提供者）。
#
# 为什么要注册而不是「删掉就算」：``python server/backend_api.py`` 仍是
# 受支持的入口，它的路由集必须与 ``create_app()`` **完全一致**
# （``tests/characterize/test_legacy_route_full_parity.py``）。

# ========== API: 增强抽卡 ==========
# ========== API: 依赖图数据 ==========
# AR03-ROUTE-G03（#59-b）B-b-4：``GET /api/dependencies`` 已迁到
# ``server/blueprints/tasks_bp.py``（业务实现位于
# ``server/services/tasks.py::build_dependency_graph_action``，SQL 在
# ``server/repositories/task_repo.py::build_dependency_graph``）
# ⇒ legacy 单体 **不再** 持有这条路由（单一路由提供者）。
#
# 响应形状保持逐字段等价：``{"nodes": [...], "edges": [...]}``；
# 节点字段 ``id`` / ``name`` / ``is_unlocked`` / ``completed``，
# 边字段 ``from``（前置） / ``to``（依赖者）；单行 ``prerequisite_ids``
# 解析失败时 **跳过** 该行的边（不中断整体）。

# ========== API: 系统导出 ==========
# AR03-ROUTE-G03（#59-b）：``GET /api/export`` 已迁到
# ``server/blueprints/config_bp.py``（导出表清单在
# ``server/services/export.py``，SQL 在 ``server/repositories/export_repo.py``）
# ⇒ legacy 单体 **不再** 持有这条路由（单一路由提供者）。

def migrate_dependency_data():
    """启动时同步: 将现有 prerequisite_ids JSON数据迁移到 task_dependencies 表"""
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) as cnt FROM task_dependencies")
        if cur.fetchone()['cnt'] > 0:
            return  # 已迁移

        cur.execute("SELECT id, prerequisite_ids FROM tasks WHERE prerequisite_ids IS NOT NULL AND prerequisite_ids != '[]'")
        count = 0
        for row in cur.fetchall():
            try:
                prereqs = json.loads(row['prerequisite_ids'] or '[]')
                for pid in prereqs:
                    cur.execute('INSERT OR IGNORE INTO task_dependencies (task_id, depends_on_task_id) VALUES (?,?)',
                               (row['id'], pid))
                count += 1
            except:
                pass
        conn.commit()
        print(f"[MIGRATE] {count} tasks with dependencies synced to task_dependencies table")
    finally:
        conn.close()


# ========== 状态评估系统 ==========

# 评估问题（1-5分）

def configure_sqlite(conn):
    journal_mode = conn.execute('PRAGMA journal_mode=WAL').fetchone()[0]
    if str(journal_mode).lower() != 'wal':
        raise RuntimeError(f'Failed to enable SQLite WAL mode: {journal_mode}')
    print(f'[DB] journal_mode={journal_mode}, busy_timeout={SQLITE_BUSY_TIMEOUT_MS}ms')


if __name__ == '__main__':
    # AR03-SCHEMA-G01：Schema 迁移的唯一编排入口是 ``server.schema.ensure_all()``。
    #
    # ``python server/backend_api.py`` 启动时，``sys.path[0]`` 是 ``server/``
    # 目录本身（不是项目根），因此 ``import server.schema`` 会
    # ``ModuleNotFoundError: No module named 'server'``。
    # 这里显式把项目根补进 ``sys.path`` —— 与 ``scripts/launch_server.py``
    # 的 CWD 约定一致，且 **不** 依赖当前工作目录。
    import sys as _sys

    _project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _project_root not in _sys.path:
        _sys.path.insert(0, _project_root)

    port = CONFIG['server']['port']
    host = CONFIG['server']['host']
    debug = CONFIG['server']['debug']
    print(f"[CONFIG] Using port: {port}")
    print(f"[CONFIG] Notes directory: {NOTES_DIR}")
    migrate_dependency_data()
    conn = get_db_connection()
    try:
        configure_sqlite(conn)
        # AR03-SCHEMA-G01：Schema 迁移的唯一编排入口是 ``server.schema.ensure_all()``。
        from server.schema import ensure_all as _ensure_all_schema

        _ensure_all_schema(conn)
        sync_all_unlock_states(conn)
        from server.app.bootstrap import recover_discard_on_startup
        recover_discard_on_startup(conn)
    finally:
        conn.close()
    app.run(host=host, port=port, debug=debug)
