"""server.app.app_factory - Phase 1 收紧版 Flask Application Factory.

设计原则（来自 docs/ARCHITECTURE_REDESIGN_2026-08-16.md §3 选定方案 C）：
- 后端 = Blueprint + Application Factory + Service/Repository 分层
- Phase 1 范围：注册 3 个 BP（tasks_bp / gacha_bp / tags_bp）+ 7 个 ensure_* schema
- Phase 2 已注册：state/schedule/feedback/timer/knowledge（5 个）
- AR03-ROUTE-G02（Issue #59-a）已注册：index_bp / agent_policy_bp
- AR03-ROUTE-G03（Issue #59-b）已注册：config_bp / prompts_bp
- 仍未接线的 stub BP（agent/discard）保留在 backend_api.py
- 入口仍可用 `python server/backend_api.py`（legacy 兼容，36/36 E2E 不受影响）
- 本工厂是**可选**入口；测试/Phase 2 可用 `create_app()` 装配新实例
"""

from flask import Flask

from server.app.config import load_config
from server.app.cors_policy import configure_cors
from server.app.extensions import get_db_connection, configure_sqlite
from server.schema import ensure_all as ensure_all_schema
from server.blueprints.tasks_bp import tasks_bp
from server.blueprints.gacha_bp import gacha_bp
from server.blueprints.health_bp import health_bp
from server.blueprints.tags_bp import tags_bp
from server.blueprints.state_bp import state_bp  # Phase 2 / Todo 1
from server.blueprints.timer_bp import timer_bp  # Phase 2 / Todo 4
from server.blueprints.schedule_bp import schedule_bp  # Phase 2 / Todo 2
from server.blueprints.knowledge_bp import knowledge_bp  # Phase 2 / Todo 5
from server.blueprints.feedback_bp import feedback_bp  # Phase 2 / Todo 3
# AR03-ROUTE-G02 / Issue #59-a：注册此前未接线的真 Blueprint。
# * index_bp —— 首页 `/` 的唯一提供者（接管 legacy 的 api_index）。
# * agent_policy_bp —— 只读的 Agent 策略状态端点。
# 自由卡的「帮我选」端点挂在 gacha_bp 上（`/api/gacha/free-card/suggestion`）。
from server.blueprints.index_bp import index_bp
from server.blueprints.agent_policy_bp import agent_policy_bp
# AR03-ROUTE-G03 / Issue #59-b（批次 B-b-1）：2 个 stub → 真 Blueprint。
# * config_bp —— 配置读写 + 系统导出（3 条路由）。
# * prompts_bp —— 提示词编辑器（5 条路由）。
from server.blueprints.config_bp import config_bp
from server.blueprints.prompts_bp import prompts_bp
# AR03-ROUTE-G03 / Issue #59-b（批次 B-b-2）：discard_bp —— 弃牌域（3 条路由）。
from server.blueprints.discard_bp import discard_bp
# AR03-ROUTE-G03 / Issue #59-b（批次 B-b-3）：agent_bp —— Agent 域（9 条路由）。
# 含 **内建** 的「AI 不得写 Obsidian」403 禁令（不再依赖兼容桥注入）。
from server.blueprints.agent_bp import agent_bp
from server.blueprints.records_bp import records_bp
from server.blueprints.exam_bank_bp import exam_bank_bp


#: 本工厂注册的 **全部** Blueprint（顺序即注册顺序）。
#:
#: 契约测试 ``test_factory_bootstrap.py`` 要求 ``server.blueprints.__all__``
#: 与本清单一致 —— 「注册了什么」必须是 **显式** 的事实，不能靠读代码猜。
REGISTERED_BLUEPRINTS = (
    tasks_bp,
    gacha_bp,
    tags_bp,
    state_bp,
    timer_bp,
    schedule_bp,
    knowledge_bp,
    feedback_bp,
    index_bp,
    agent_policy_bp,
    config_bp,
    prompts_bp,
    discard_bp,
    agent_bp,
    records_bp,
    exam_bank_bp,
    health_bp,
)


def create_app(config=None):
    """Build and configure the Flask app instance.

    Returns a fully-wired Flask app with:
    - CORS restricted by shared local-origin policy
    - 3 Blueprints registered (tasks / gacha / tags)
    - All 7 ensure_* schema applied (idempotent)

    Note: 9 other Blueprints remain in backend_api.py for Phase 1.
    Use `python server/backend_api.py` to run the legacy full app (36/36 E2E).
    """
    cfg = config or load_config()
    app = Flask(
        __name__,
        static_folder=cfg["_static_dir"],
        static_url_path="/static",
    )
    configure_cors(app, cfg)
    # Inject derived paths into app.config for blueprints to read.
    # #142：知识根及派生目录由 ``server.app.config`` 唯一解析 ⇒
    # Factory 与 Legacy 入口注入同一组绝对路径结果。
    app.config["_db_path"] = cfg["_db_path"]
    if cfg.get("_knowledge_root"):
        app.config["_knowledge_root"] = cfg["_knowledge_root"]
    if cfg.get("_knowledge_root_source"):
        app.config["_knowledge_root_source"] = cfg["_knowledge_root_source"]
    app.config["_notes_dir"] = cfg["_notes_dir"]
    app.config["_project_root"] = cfg["_project_root"]
    # AR03-ROUTE-G03（#59-b）：把配置 **子对象** 也注入 app.config，
    # 让 ``GET /api/config`` **不必** 再去读 ``config/config.json``
    # （合成环境下那会碰到真实配置文件 ⇒ 红线）。
    for _section in ("server", "obsidian", "api", "database"):
        _value = cfg.get(_section)
        if isinstance(_value, dict):
            app.config[_section] = dict(_value)
    # 配置 / 提示词的写入路径可被 cfg 覆盖
    # （合成环境注入自己的路径 ⇒ 绝不写真实项目的文件）。
    # 缺省时不写这个键 ⇒ 各服务自行回落到项目根下的默认位置。
    if cfg.get("_config_path"):
        app.config["_config_path"] = cfg["_config_path"]
    if cfg.get("_prompts_dir"):
        app.config["_prompts_dir"] = cfg["_prompts_dir"]
    # AR03-ROUTE-G02：Agent 策略目录可被 cfg 覆盖（测试注入合成目录）。
    # 缺省时各 Blueprint 自行回退到 ``<project_root>/data/agent-policy``。
    if cfg.get("_agent_policy_dir"):
        app.config["_agent_policy_dir"] = cfg["_agent_policy_dir"]
    # AR03-ROUTE-G03（#59-b）：raw / 已分类 目录可被 cfg 覆盖。
    # #142：缺省时它们由解析后的知识根派生（旧布局为
    # ``<project_root>/src/notes/{未分类,已分类}``，**不**在 vault 里）。
    if cfg.get("_raw_dir"):
        app.config["_raw_dir"] = cfg["_raw_dir"]
    if cfg.get("_classified_dir"):
        app.config["_classified_dir"] = cfg["_classified_dir"]

    # AR03-ROUTE-G03（#59-b）：扩展层必须 **先于** schema 初始化装配 ——
    # ``init_extensions`` 把 DB 路径记录到 app 对象上，此后
    # ``get_db_path()`` 才可用（Service 层的 ``service_transaction``
    # 依赖它，例如 ``GET /api/export``）。
    from server.app.extensions import get_db_connection, configure_sqlite
    from server.extensions import init_extensions

    init_extensions(app, cfg["_db_path"])

    conn = get_db_connection(cfg)
    try:
        # P0 fix 2026-08-16 (bug 1): enable foreign_keys BEFORE running
        # ensure_all so that schema with FOREIGN KEY clauses is created
        # with FK enforcement active. Without this, SQLite defaults to
        # foreign_keys=OFF and would silently allow orphan references.
        conn.execute("PRAGMA foreign_keys=ON")
        configure_sqlite(conn)
        ensure_all_schema(conn)
    finally:
        conn.close()

    app.register_blueprint(tasks_bp)
    app.register_blueprint(gacha_bp)
    app.register_blueprint(tags_bp)
    app.register_blueprint(state_bp)  # Phase 2 / Todo 1 (11 endpoints)
    app.register_blueprint(timer_bp)  # Phase 2 / Todo 4 (5 endpoints)
    app.register_blueprint(schedule_bp)  # Phase 2 / Todo 2 (8 endpoints)
    app.register_blueprint(knowledge_bp)  # Phase 2 / Todo 5 (9 endpoints)
    app.register_blueprint(feedback_bp)  # Phase 2 / Todo 3 (3 endpoints)
    # AR03-ROUTE-G02 / Issue #59-a：此前未接线的真 Blueprint。
    app.register_blueprint(index_bp)               # GET /
    app.register_blueprint(agent_policy_bp)        # GET /api/agent-policy/status
    # AR03-ROUTE-G03 / Issue #59-b（批次 B-b-1）：2 个 stub → 真 Blueprint。
    app.register_blueprint(config_bp)              # GET/POST config + GET export
    app.register_blueprint(prompts_bp)             # 5 条提示词编辑路由
    # AR03-ROUTE-G03 / Issue #59-b（批次 B-b-2）：弃牌域 3 条路由。
    app.register_blueprint(discard_bp)             # GET pile / POST restore / POST move-to-discard
    # AR03-ROUTE-G03 / Issue #59-b（批次 B-b-3）：Agent 域 9 条路由。
    # ⚠️ ``/api/agent/save-note`` 的 403 禁令 **内建** 在 agent_bp 里。
    app.register_blueprint(agent_bp)              # agents / prompt / raw / vault / process / save-note / import-tasks
    app.register_blueprint(records_bp)            # M03 records / named reads / litorbit
    app.register_blueprint(exam_bank_bp)          # local exam bank / practice / grading / corrections

    # AR03-ROUTE-G03（#59-b）B-b-4：兼容桥 **已退役**（墓碑文件，
    # ``server/app/legacy_compat.py``）。装配流程 **不再** import 它。
    # 全部 14 个域都已迁成真 Blueprint ⇒ 单一路由提供者成立。

    app.register_blueprint(health_bp)

    return app


__all__ = ["create_app"]
