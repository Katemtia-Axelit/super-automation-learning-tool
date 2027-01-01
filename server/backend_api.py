from flask import Flask
import os

# ⚠️ ``server.*`` 是 **包内绝对导入** ⇒ 以脚本方式运行
# （``python server/backend_api.py``）时，Python 只把 ``server/`` 放进
# ``sys.path``，**项目根不在** ⇒ ``import server.*`` 会 ``ModuleNotFoundError``。
# 必须先显式把项目根加进 ``sys.path``（与 ``scripts/launch_server.py`` 的
# CWD 约定一致，不依赖当前工作目录）。
import sys as _sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in _sys.path:
    _sys.path.insert(0, _PROJECT_ROOT)

def load_config():
    """再导出 ``server.app.config.load_config``（配置的唯一 owner）。

    BE-6（#117）：legacy 入口不再持有自己的加载器。返回值形状保持兼容
    —— 旧实现返回 ``config/config.json`` 的原始内容（缺文件时是默认值），
    调用方只读 ``server`` / ``obsidian`` / ``database`` 三段。
    """
    from server.app.config import load_config as _load_config

    return _load_config()

CONFIG = load_config()

from server.app.cors_policy import configure_cors as _configure_cors  # noqa: E402

_STATIC_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'static')
app = Flask(__name__, static_folder=_STATIC_DIR, static_url_path='/static')
_configure_cors(app, CONFIG)
del _configure_cors

DATA_DIR = "data"
_raw_db_path = CONFIG.get("_db_path")
if isinstance(_raw_db_path, str) and _raw_db_path.strip():
    DB_PATH = (
        _raw_db_path
        if os.path.isabs(_raw_db_path)
        else os.path.abspath(os.path.join(_PROJECT_ROOT, _raw_db_path))
    )
else:
    _rel_db_path = (CONFIG.get("database") or {}).get("task_db_path")
    if not isinstance(_rel_db_path, str) or not _rel_db_path.strip():
        raise ValueError("Invalid database path in CONFIG")
    DB_PATH = (
        _rel_db_path
        if os.path.isabs(_rel_db_path)
        else os.path.abspath(os.path.join(_PROJECT_ROOT, _rel_db_path))
    )
del _raw_db_path
# #142：知识根及派生路径均由 ``server.app.config`` 唯一解析，
# 与 Factory 使用同一结果（不再读 ``CONFIG['obsidian']['notes_directory']`` 裸字符串）。
NOTES_DIR = CONFIG['_notes_dir']

# ---------------------------------------------------------------------------
# AR03-ROUTE-G03（#59-b）：路由全部由 **真 Blueprint** 提供。legacy 模块入口
# **不持有** 自己的实现，只 **注册** 与 ``create_app()`` 相同的 Blueprint
# ⇒ 业务逻辑仍然只有 **一个** 事实源（单一路由提供者）。
#
# 为什么要「注册」而不是「删掉就算」：``python server/backend_api.py`` 仍是
# 受支持的入口，它的路由集必须与 ``create_app()`` **完全一致**
# （``tests/characterize/test_legacy_route_full_parity.py``）。
from server.blueprints.config_bp import config_bp
from server.blueprints.prompts_bp import prompts_bp
from server.blueprints.discard_bp import discard_bp
from server.blueprints.agent_bp import agent_bp
# AR03-ROUTE-G03（#59-b）B-b-4：任务域（``/api/tasks*`` + ``/api/dependencies``）
# 也归 **真 Blueprint** 所有。
from server.blueprints.tasks_bp import tasks_bp
from server.blueprints.health_bp import health_bp
from server.blueprints.gacha_bp import gacha_bp
from server.blueprints.knowledge_bp import knowledge_bp
from server.blueprints.tags_bp import tags_bp
from server.blueprints.schedule_bp import schedule_bp
from server.blueprints.state_bp import state_bp
from server.blueprints.feedback_bp import feedback_bp
from server.blueprints.timer_bp import timer_bp
from server.blueprints.index_bp import index_bp
from server.blueprints.agent_policy_bp import agent_policy_bp
from server.blueprints.records_bp import records_bp
from server.blueprints.exam_bank_bp import exam_bank_bp

# 让 Blueprint 读到与 legacy 相同的配置子对象（否则 ``GET /api/config``
# 会自己再去读 ``config/config.json``）。
for _section in ('server', 'obsidian', 'api', 'database'):
    _value = CONFIG.get(_section)
    if isinstance(_value, dict):
        app.config[_section] = dict(_value)

app.config["_project_root"] = _PROJECT_ROOT
app.config["_knowledge_root"] = CONFIG["_knowledge_root"]
app.config["_knowledge_root_source"] = CONFIG["_knowledge_root_source"]
app.config["_notes_dir"] = NOTES_DIR
# #142：与 Factory 注入同一组派生绝对路径（覆盖合成环境的 raw/prompts 等）。
for _key in ("_prompts_dir", "_raw_dir", "_classified_dir", "_config_path"):
    if CONFIG.get(_key):
        app.config[_key] = CONFIG[_key]
del _key
# 与 ``create_app()`` 注册 **同一批** Blueprint（单一路由提供者）。
for _bp in (
    config_bp,
    prompts_bp,
    discard_bp,
    agent_bp,
    tasks_bp,
    health_bp,
    gacha_bp,
    knowledge_bp,
    tags_bp,
    schedule_bp,
    state_bp,
    feedback_bp,
    timer_bp,
    index_bp,
    agent_policy_bp,
    records_bp,
    exam_bank_bp,
):
    app.register_blueprint(_bp)
del _bp, _section, _value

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
# ⇒ legacy 入口也要把 DB 路径登记到 **自己的** app 对象上，否则走
# ``service_transaction`` 的只读 Service（``GET /api/export``）会失败。
#
# ⚠️ 这里 **直接** 写 app 对象（而不是调用 ``init_extensions``）：
# ``init_extensions`` 会更新进程级兜底 ``_LAST_DB_PATH`` ⇒ legacy 单体的
# 导入会 **污染** Factory 的兜底路径。权威存储是 app 对象，legacy 只写
# 自己的那一份。
app.extensions.setdefault("sal", {})
app.extensions["sal"]["db_path"] = DB_PATH
app.config["_db_path"] = DB_PATH

# BE-6（#117）：模型与枚举的唯一 owner 是 ``server.domain.models``（此前本文件
# 另持一份逐字副本）。再导出同一批对象，历史导入路径仍然可用。
from server.domain.models import (  # noqa: E402,F401
    EnergyRequired,
    RepeatType,
    Resistance,
    Task,
    TaskCategory,
    TaskProfile,
)

SQLITE_BUSY_TIMEOUT_MS = 30_000

# 连接助手不再由本模块持有：唯一实现在 ``server.extensions``
# （``get_db_connection`` / ``make_request_conn``），本文件不直连数据库。

# AR03-FE-P0：反馈域取值域常量的唯一权威在 ``server.services.feedback``
# （此前本文件另持一份逐字副本）。BE-6（#117）：``ensure_*`` / ``insert_*``
# 转发壳已全部退役（没有活跃调用者），各域 Schema 由
# ``server.schema.ensure_all()`` 统一编排；这里只留下常量。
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

# #116：任务写入（``delete_task`` / ``_complete_task`` / ``chain_unlock``）的唯一
# 实现在 ``server.repositories.task_repo`` 与 ``server.services.tasks``。

# ============================================================================
# AR03-ROUTE-G03（#59-b）B-b-4：任务域 10 条路由全部由
# ``server/blueprints/tasks_bp.py`` 提供（legacy 入口在模块顶部注册
# **同一个** Blueprint 实例） ⇒ 两个入口只有一个 HTTP 事实源
# （``tests/characterize/test_legacy_route_full_parity.py`` 锁定）。
# ============================================================================

if __name__ == '__main__':
    print(f"[CONFIG] Using port: {CONFIG['server']['port']}")
    print(f"[CONFIG] Notes directory: {NOTES_DIR}")
    print(f"[CONFIG] Knowledge root: {CONFIG['_knowledge_root']} ({CONFIG['_knowledge_root_source']})")
    # BE-6（#117）：启动编排的唯一实现在 ``server.app.bootstrap``
    # ⇒ 本入口不再持有第二份顺序（configure → ensure_all → 同步 → run）。
    from server.app.bootstrap import run_legacy_entrypoint as _run

    _run(
        app,
        DB_PATH,
        host=CONFIG['server']['host'],
        port=CONFIG['server']['port'],
        debug=CONFIG['server']['debug'],
    )
