"""server.services.agent — Agent 域的业务编排。

AR03-P2 / Stage 6
-----------------
Stage 6 之前，Agent 域（9 条路由）完全住在 legacy 单体
``server/backend_api.py`` 里，由兼容桥转发。兼容桥还额外注入了一个
"禁止写 Obsidian"的 403 视图函数 —— 那是一种 **打补丁** 式的护栏，
容易在桥被删除时失效。

Stage 6 把它变成 **真 Blueprint**，并把业务规则下沉到本模块：

* **Agent 词表**（:data:`AGENT_CONFIG`）与标签词表；
* **文件清单**（raw / vault / prompts）→ :mod:`server.repositories.vault_repo`；
* **提示词解析** → :func:`resolve_prompt_path`；
* **产出解析与任务导入** → :func:`parse_import_payload` /
  :func:`import_tasks`；
* **"AI 不得写 Obsidian 笔记"** 的策略 → :func:`save_note_blocked`
  （**内建**，不再依赖兼容桥注入）。

产品边界（重要）
----------------
按 ``NO_API_AGENT_INTERACTION_PRODUCT_DIRECTION_20261023``：
Agent 交互的 **主路径** 是"复制提示词 → 外部聊天 → 手动粘贴产出回来"，
本应用 **不** 内置模型 API 作为默认路径。

因此：

* ``/api/agent/process``（服务端直接调 LLM）保留为 **可选** 能力，
  但它 **不** 是默认路径；
* ``/api/agent/import-tasks``（手动粘贴产出 → 解析 → 导入）是主路径；
* ``/api/agent/save-note`` **必须** 返回 **403** 且 **零文件写入**。

安全边界
--------
* 所有文件路径必须先过 :func:`safe_raw_path` / :func:`safe_vault_path`
  / :func:`safe_prompt_basename`，拒绝 ``..``、绝对路径、越界路径；
* raw 域只读 ``.txt``，vault 域只读 ``.md``；
* 本模块 **绝不** 写 vault。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from server.repositories import vault_repo
from server.repositories.db import service_transaction
from server.services import tasks as task_service

__all__ = [
    "ACTION_LABELS",
    "AGENT_CONFIG",
    "INPUT_TYPE_LABELS",
    "SUBJECT_MAP",
    "build_m03_agent_context",
    "build_m03_agent_context_action",
    "build_task_context",
    "build_task_context_action",
    "build_process_user_message",
    "import_tasks",
    "import_tasks_action",
    "list_agents",
    "list_raw_files",
    "list_vault_files",
    "litorbit_command_action",
    "litorbit_read_action",
    "load_prompt",
    "load_steward_prompt",
    "parse_import_payload",
    "process_agent_action",
    "read_agent_prompt",
    "read_raw_file",
    "read_vault_file",
    "resolve_prompt_path",
    "safe_prompt_basename",
    "save_note_blocked",
]


# ---------------------------------------------------------------------------
# 词表
# ---------------------------------------------------------------------------

#: 科目缩写 → vault 目录名。
SUBJECT_MAP = {
    "高数": "高等数学",
    "大物": "大学物理",
    "线代": "线性代数",
    "英语": "英语四级",
    "英语四级": "英语四级",
    "计算机": "计算机",
    "电子技术": "电子技术",
}

#: Agent 清单。
AGENT_CONFIG: Dict[str, Dict[str, Any]] = {
    "note_organizer": {
        "name": "笔记整理师",
        "desc": "读取原始录音转写文件，重构为结构化Markdown笔记",
        "icon": "fa-file-pen",
        "prompt_file": "笔记整理师",
        "input_type": "raw_file",
        "actions": ["save_note"],
    },
    "knowledge_extractor": {
        "name": "知识点整理师",
        "desc": "从已有笔记提取核心知识点，生成标准知识点文件",
        "icon": "fa-lightbulb",
        "prompt_file": "知识点整理师",
        "input_type": "vault_note",
        "actions": ["save_knowledge"],
    },
    "structure_reviewer": {
        "name": "结构审查师",
        "desc": "检查笔记格式、链接、Mermaid/Callout语法",
        "icon": "fa-check-double",
        "prompt_file": "结构审查师",
        "input_type": "vault_note",
        "actions": [],
    },
    "content_reviewer": {
        "name": "内容审查师",
        "desc": "检查事实准确性、逻辑一致性、可读性",
        "icon": "fa-magnifying-glass",
        "prompt_file": "内容审查师",
        "input_type": "vault_note",
        "actions": [],
    },
    "task_publisher": {
        "name": "AI任务发布",
        "desc": "用自然语言批量创建学习任务",
        "icon": "fa-wand-magic-sparkles",
        "prompt_file": "AI_assistant_prompt.md",
        "input_type": "text",
        "actions": ["import_tasks"],
    },
}

#: 输入类型标签。
INPUT_TYPE_LABELS = {
    "raw_file": "从未分类/已分类目录选择 txt 文件",
    "vault_note": "从 Vault 选择 Markdown 笔记",
    "text": "纯文本输入（自然语言）",
}

#: 动作标签。三个写动作 **全部标记为不可用** —— AI 不得写 Obsidian 笔记，
#: 也不得直接改任务库；产出由用户手动导入（``import_tasks``）。
ACTION_LABELS = {
    "save_note": "保存笔记到 Vault（写操作，本模式不可用）",
    "save_knowledge": "保存知识点到 Vault（写操作，本模式不可用）",
    "import_tasks": "导入任务（写操作，本模式不可用）",
}


# ---------------------------------------------------------------------------
# 路径安全（委托给 vault_repo，本模块保留同名薄封装）
# ---------------------------------------------------------------------------

def safe_raw_path(
    rel: Any, notes_dir: str, raw_dir: Optional[str] = None,
    classified_dir: Optional[str] = None,
) -> Optional[str]:
    """把 raw 域相对路径解析为安全绝对路径；非法返回 ``None``。"""
    return vault_repo.safe_raw_path(rel, notes_dir, raw_dir, classified_dir)


def safe_vault_path(rel: Any, notes_dir: str) -> Optional[str]:
    """把 vault 相对路径解析为安全绝对路径；非法返回 ``None``。"""
    return vault_repo.safe_vault_path(rel, notes_dir)


def safe_prompt_basename(name: Any) -> Optional[str]:
    """只允许 prompts 根目录下的 ``.md`` 文件名；非法返回 ``None``。"""
    from server.services import prompts as prompt_service

    return prompt_service.safe_basename(name)


def resolve_prompt_path(prompt_file: Any, prompts_dir: str) -> Optional[str]:
    """把提示词文件名解析为绝对路径；不存在或越界返回 ``None``。

    找不到时尝试补 ``.md`` 扩展名。
    """
    if not prompt_file or not isinstance(prompt_file, str):
        return None
    from server.repositories.vault_repo import _safe_join

    base = os.path.abspath(prompts_dir)
    safe = _safe_join(base, prompt_file)
    if safe is None:
        return None
    if os.path.isfile(safe):
        return safe
    if not safe.endswith(".md"):
        alt = safe + ".md"
        if os.path.isfile(alt):
            return alt
    return None


# ---------------------------------------------------------------------------
# 只读视图
# ---------------------------------------------------------------------------

def list_agents() -> List[Dict[str, Any]]:
    """列出可用 Agent（前端下拉框）。"""
    return [
        {
            "id": agent_id,
            "name": config.get("name", agent_id),
            "desc": config.get("desc", ""),
            "icon": config.get("icon", ""),
            "input_type": config.get("input_type", "text"),
            "input_type_label": INPUT_TYPE_LABELS.get(
                config.get("input_type", "text"), config.get("input_type", "text")
            ),
            "actions": list(config.get("actions", [])),
            "action_labels": [
                ACTION_LABELS.get(action, action)
                for action in config.get("actions", [])
            ],
            "prompt_file": config.get("prompt_file", ""),
        }
        for agent_id, config in AGENT_CONFIG.items()
    ]


def list_raw_files(
    notes_dir: str, raw_dir: Optional[str] = None,
    classified_dir: Optional[str] = None, subdir: str = "",
) -> Dict[str, Any]:
    """列出 raw 域的 ``.txt`` 文件与子目录。"""
    return vault_repo.list_raw_txt_files(
        notes_dir, raw_dir, classified_dir, subdir
    )


def list_vault_files(notes_dir: str, subject: str = "") -> Dict[str, Any]:
    """列出 vault 中可供审查 / 处理的笔记文件。"""
    return vault_repo.list_vault_markdown_files(notes_dir, subject)


def read_raw_file(
    rel: Any, notes_dir: str, raw_dir: Optional[str] = None,
    classified_dir: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """读取 raw 域 ``.txt`` 内容；非法路径返回 ``None``。"""
    return vault_repo.read_raw_txt_file(rel, notes_dir, raw_dir, classified_dir)


def read_vault_file(rel: Any, notes_dir: str) -> Optional[Dict[str, Any]]:
    """读取 vault ``.md`` 内容；非法路径返回 ``None``。"""
    return vault_repo.read_vault_markdown_file(rel, notes_dir)


def load_prompt(agent_id: str, prompts_dir: str) -> Optional[str]:
    """读取某个 Agent 的 **提示词正文**；不存在返回 ``None``。

    与 :func:`read_agent_prompt` 的区别：后者返回 **结构化元信息**
    （含 ``exists`` 标记，供前端展示），本函数只给 "能不能拿到提示词
    正文" 用（例如 ``/api/agent/process``）。
    """
    config = AGENT_CONFIG.get(agent_id)
    if not config:
        return None
    prompt_path = resolve_prompt_path(config["prompt_file"], prompts_dir)
    if not prompt_path:
        return None
    with open(prompt_path, "r", encoding="utf-8") as handle:
        return handle.read()


def read_agent_prompt(
    agent_id: str, prompts_dir: str
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """读取某个 Agent 的提示词。

    返回 ``(payload, error)``：

    * 无效 Agent → ``(None, "无效的Agent")``；
    * 提示词文件不存在 → ``({"agent_id", "prompt_file", "exists": False,
      "content": "", "size": 0}, None)``（**不是** 错误）；
    * 成功 → ``({"agent_id", "prompt_file", "exists": True, "size",
      "content"}, None)``。
    """
    config = AGENT_CONFIG.get(agent_id)
    if not config:
        return None, "无效的Agent"
    prompt_path = resolve_prompt_path(config["prompt_file"], prompts_dir)
    if not prompt_path:
        return (
            {
                "agent_id": agent_id,
                "prompt_file": config["prompt_file"],
                "exists": False,
                "content": "",
                "size": 0,
            },
            None,
        )
    stat = os.stat(prompt_path)
    with open(prompt_path, "r", encoding="utf-8") as handle:
        content = handle.read()
    return (
        {
            "agent_id": agent_id,
            "prompt_file": os.path.basename(prompt_path),
            "exists": True,
            "size": stat.st_size,
            "content": content,
        },
        None,
    )


def build_task_context(conn) -> Optional[str]:
    """构建现有任务上下文，供任务发布 Agent 参考（含依赖关系，排除已归档任务）。

    没有未完成活跃任务时返回 ``None``。
    """
    cursor = conn.cursor()
    cols = {
        row[1]
        for row in cursor.execute("PRAGMA table_info(tasks)").fetchall()
    }
    if "is_archived" in cols:
        cursor.execute(
            "SELECT id, name, prerequisite_ids, is_unlocked, completed, repeat_type "
            "FROM tasks WHERE completed=0 "
            "AND (is_archived = 0 OR is_archived IS NULL) ORDER BY id"
        )
    else:
        cursor.execute(
            "SELECT id, name, prerequisite_ids, is_unlocked, completed, repeat_type "
            "FROM tasks WHERE completed=0 ORDER BY id"
        )
    rows = [dict(row) for row in cursor.fetchall()]
    if not rows:
        return None
    lines = ["=== 现有任务列表（供参考，不要重复创建） ==="]
    for row in rows:
        try:
            prereqs = json.loads(row["prerequisite_ids"] or "[]")
        except (json.JSONDecodeError, TypeError):
            prereqs = []
        dep_str = f", 前置依赖: {prereqs}" if prereqs else ""
        status = "已锁定" if not row.get("is_unlocked") else "可用"
        lines.append(f'ID={row["id"]} [{status}] {row["name"]}{dep_str}')
    return "\n".join(lines)


def build_m03_agent_context(
    conn,
    *,
    date_str: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """只读组装现有 Agent 任务上下文 + M03 按日/跨日摘要（不含路径/密钥/笔记正文）。"""
    from server.services import records as records_service

    task_context = build_task_context(conn)
    if start_date is not None or end_date is not None:
        if not start_date or not end_date:
            return None, "Both start_date and end_date are required"
        m03_summary, err = records_service.get_cross_day_summary(
            conn, start_date, end_date
        )
        mode = "range"
    else:
        m03_summary, err = records_service.get_daily_summary(conn, date_str)
        mode = "daily"
    if err is not None:
        return None, err

    return {
        "mode": mode,
        "task_context": task_context,
        "m03": m03_summary,
        "privacy_notice": (
            "本上下文仅包含活跃任务清单与 M03 结构化只读摘要，不含本地路径、密钥或笔记正文。"
        ),
    }, None


def build_m03_agent_context_action(
    *,
    date_str: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """只读：返回现有 Agent 任务上下文 + M03 摘要。"""
    with service_transaction(commit=False) as conn:
        return build_m03_agent_context(
            conn,
            date_str=date_str,
            start_date=start_date,
            end_date=end_date,
        )


def litorbit_read_action(
    params: Dict[str, Any],
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    """Litorbit 薄只读入口：委托 ``records`` 域统一读取。"""
    from server.services import records as records_service

    return records_service.execute_litorbit_read_action(params)


def litorbit_command_action(
    payload: Dict[str, Any],
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    """Litorbit 薄命令入口：委托 ``records`` 域统一执行，禁止 Vault 写入。"""
    from server.services import records as records_service

    return records_service.execute_litorbit_command_action(payload)


# ---------------------------------------------------------------------------
# 产出导入（手动粘贴 → 解析 → 导入）
# ---------------------------------------------------------------------------

#: 从 Markdown 代码块里提取 JSON。
_JSON_BLOCK = re.compile(r"```(?:json)?\s*\n?(.*?)\n?```", re.DOTALL)

#: 难度中文 → 英文。
_RESISTANCE_MAP = {"低": "low", "中": "medium", "高": "high"}

#: 精力中文 → 英文。
_ENERGY_MAP = {"低": "low", "中": "medium", "高": "high"}


def parse_import_payload(raw_output: Any) -> Tuple[Optional[List[Dict[str, Any]]], Optional[str]]:
    """解析 Agent 产出里的任务 JSON。

    返回 ``(tasks, error_message)``：

    * JSON 解析失败 → ``(None, "无法解析JSON，请确认输出格式")``；
    * 没有任务 → ``(None, "未找到可导入的任务")``；
    * 成功 → ``(tasks, None)``。

    兼容两种形状：``{"tasks": [...]}`` 与 ``{"task": {...}}``。
    """
    text = raw_output if isinstance(raw_output, str) else ""
    match = _JSON_BLOCK.search(text)
    raw_json = match.group(1) if match else text
    try:
        task_data = json.loads(raw_json)
    except (json.JSONDecodeError, TypeError):
        return None, "无法解析JSON，请确认输出格式"
    if not isinstance(task_data, dict):
        return None, "无法解析JSON，请确认输出格式"
    tasks = task_data.get("tasks") or (
        [task_data.get("task")] if task_data.get("task") else []
    )
    if not tasks:
        return None, "未找到可导入的任务"
    return list(tasks), None


def _normalize_import_task(raw: Dict[str, Any]) -> Dict[str, Any]:
    """把一条 Agent 产出的任务归一为内部字段形状。"""
    difficulty = str(raw.get("difficulty", raw.get("resistance", "中")))
    energy = str(raw.get("energy_required", raw.get("energy", "中")))
    return {
        "name": raw.get("name", "未命名"),
        "category": raw.get("category", "daily"),
        "estimated_time": raw.get("estimated_time", 30),
        "deadline": raw.get("deadline"),
        "resistance": _RESISTANCE_MAP.get(difficulty, "medium"),
        "energy_required": _ENERGY_MAP.get(energy, "medium"),
        "priority": raw.get("priority", 5),
        "repeat_type": raw.get("repeat_type", "none"),
        "tags": raw.get("tags", []),
        "prerequisite_ids": raw.get("prerequisite_ids", []),
    }


def import_tasks(conn, raw_output: Any) -> Dict[str, Any]:
    """把 Agent 产出解析成任务并写入数据库。

    返回 ``{"imported": int, "tasks": [...], "errors": [...]}``。

    * 解析失败 → ``{"error": "..."}``（调用方转 400）；
    * 单条任务失败 **不** 中断整体导入，失败原因进 ``errors``。
    """
    tasks, error = parse_import_payload(raw_output)
    if error is not None:
        return {"error": error}

    imported: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    for raw in tasks:
        if not isinstance(raw, dict) or not raw.get("name"):
            continue
        payload = _normalize_import_task(raw)
        task_id, task_error = task_service.create_task(conn, payload)
        if task_error is not None or task_id is None:
            errors.append({"name": raw.get("name", "?"), "error": task_error or "创建失败"})
            continue
        imported.append({"id": task_id, "name": raw.get("name")})
    return {"imported": len(imported), "tasks": imported, "errors": errors}


# ---------------------------------------------------------------------------
# 自持事务的整体动作入口（AR03-P2 / P2 收尾）
# ---------------------------------------------------------------------------
#
# 事务边界 **下沉到 Service**：Blueprint 只做「解析请求 → 调 Service →
# 组装响应」。提交时机与迁移前逐条等价（退出 with 时提交，异常回滚）。


def build_task_context_action() -> Optional[str]:
    """只读：构建现有任务上下文。"""
    with service_transaction(commit=False) as conn:
        return build_task_context(conn)


def import_tasks_action(raw_output: Any) -> Dict[str, Any]:
    """把 Agent 产出解析成任务并写入（自持事务）。

    批量导入的 **多任务写入** 在 **同一连接、同一事务** 内完成 ——
    原子性与迁移前逐条等价。
    """
    with service_transaction() as conn:
        return import_tasks(conn, raw_output)


# ---------------------------------------------------------------------------
# 策略：AI 不得写 Obsidian 笔记
# ---------------------------------------------------------------------------

def save_note_blocked() -> Dict[str, Any]:
    """返回"AI 写笔记被拒绝"的错误载荷。

    **零副作用** —— 本函数 **不** 写任何文件。

    该策略由用户设定：AI 可以改动普通任务，但 **不得** 写入 Obsidian
    知识库。此前由兼容桥注入视图函数实现；Stage 6 起 **内建** 在
    真 Blueprint 里，不再依赖桥。
    """
    return {
        "error": "AI knowledge-base writes are disabled"
    }


def load_steward_prompt(project_root: Optional[str] = None) -> Dict[str, Any]:
    """只读读取 ``static/bootstrap-steward-prompt.txt`` 的版本与场景索引（不复制正文）。"""
    root = (
        os.path.abspath(project_root)
        if project_root
        else os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    )
    prompt_path = os.path.join(root, "static", "bootstrap-steward-prompt.txt")
    rel_source = "static/bootstrap-steward-prompt.txt"
    if not os.path.isfile(prompt_path):
        return {
            "exists": False,
            "source": rel_source,
            "version": None,
            "line_count": 0,
            "sections": [],
            "scenarios": [
                {"id": "initial_steward", "label": "初次管家引导"},
                {"id": "policy_review", "label": "策略复盘与微调"},
                {"id": "refusal_consultation", "label": "长期拒绝原因咨询"},
            ],
        }
    try:
        with open(prompt_path, "r", encoding="utf-8") as handle:
            raw = handle.read()
    except (OSError, UnicodeDecodeError):
        return {
            "exists": False,
            "source": rel_source,
            "version": None,
            "line_count": 0,
            "sections": [],
            "scenarios": [],
        }

    lines = raw.splitlines()
    sections: List[str] = []
    for idx, line in enumerate(lines):
        if idx > 0 and line.strip() and set(line.strip()) <= {"-", "="}:
            title = lines[idx - 1].strip()
            if title and title not in sections:
                sections.append(title)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    return {
        "exists": True,
        "source": rel_source,
        "version": f"steward-{digest}",
        "line_count": len(lines),
        "sections": sections,
        "scenarios": [
            {"id": "initial_steward", "label": "初次管家引导"},
            {"id": "policy_review", "label": "策略复盘与微调"},
            {"id": "refusal_consultation", "label": "长期拒绝原因咨询"},
        ],
    }


# ---------------------------------------------------------------------------
# 服务端直调 LLM（可选能力，**非** 默认产品路径）
# ---------------------------------------------------------------------------
#
# 按 ``NO_API_AGENT_INTERACTION_PRODUCT_DIRECTION_20261023``：Agent 交互的
# **主路径** 是"复制提示词 → 外部聊天 → 手动粘贴产出回来"。
# ``/api/agent/process``（服务端直调 LLM）保留为 **可选** 能力。
#
# 本节把 legacy ``api_agent_process`` 的业务编排下沉到这里：
# * 构建用户消息（文件正文 + 路径上下文）；
# * 加载并拼接提示词；
# * 调用 :mod:`server.ai.llm_client`。
#
# 网络调用本身在 ``llm_client`` 里 —— 本模块 **不** 碰 urllib。

#: 任务发布 Agent 的附加模板文件名。
TASK_PUBLISHER_TEMPLATE = "AI_自然语言模板.md"


def _read_text_file(path: str) -> Optional[str]:
    """读一个文本文件；读不了返回 ``None``。"""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return None


def build_process_user_message(
    agent_id: str,
    file_paths: List[str],
    user_text: str,
    notes_dir: str,
    raw_dir: Optional[str] = None,
    classified_dir: Optional[str] = None,
    task_context: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str], Optional[int]]:
    """构建 ``/api/agent/process`` 的用户消息。

    返回 ``(user_message, error, status_code)``：

    * ``(msg, None, None)`` —— 成功；
    * ``(None, "无效的Agent", 400)``；
    * ``(None, "文件不存在: {fp}", 404)``；
    * ``(None, "笔记不存在: {fp}", 404)``；
    * ``(None, "未找到有效文件"/"未找到有效笔记", 400)``；
    * ``(None, "请输入任务描述", 400)``。
    """
    config = AGENT_CONFIG.get(agent_id)
    if not config:
        return None, "无效的Agent", 400

    input_type = config["input_type"]
    parts: List[str] = []

    if input_type == "raw_file" and file_paths:
        for rel in file_paths:
            resolved = safe_raw_path(rel, notes_dir, raw_dir, classified_dir)
            if not resolved:
                # 与 legacy 一致：先试 raw 目录，再试 已分类/ 目录。
                resolved = safe_raw_path(
                    rel, notes_dir, raw_dir, classified_dir
                )
            if not resolved:
                return None, f"文件不存在: {rel}", 404
            content = _read_text_file(resolved)
            if content is None:
                return None, f"文件不存在: {rel}", 404
            subject = None
            for abbr, full in SUBJECT_MAP.items():
                if abbr in rel:
                    subject = full
                    break
            subject_str = f"\n科目: {subject}" if subject else ""
            parts.append(f"=== 文件: {rel} ==={subject_str}\n\n{content}")
        if not parts:
            return None, "未找到有效文件", 400

    elif input_type == "vault_note" and file_paths:
        for rel in file_paths:
            resolved = safe_vault_path(rel, notes_dir)
            if not resolved:
                return None, f"笔记不存在: {rel}", 404
            content = _read_text_file(resolved)
            if content is None:
                return None, f"笔记不存在: {rel}", 404
            parts.append(f"=== 笔记文件: {rel} ===\n\n{content}")
        if not parts:
            return None, "未找到有效笔记", 400

    elif input_type == "text":
        if not user_text:
            return None, "请输入任务描述", 400
        parts.append(user_text)
        # 任务发布 Agent 注入现有任务上下文（含依赖关系）。
        if agent_id == "task_publisher" and task_context:
            parts.append(task_context)
    else:
        parts.append(user_text or "")

    return "\n\n---\n\n".join(parts), None, None


def build_process_prompt(agent_id: str, prompts_dir: str) -> Tuple[Optional[str], Optional[str]]:
    """加载 Agent 的提示词（含任务发布 Agent 的附加模板）。

    返回 ``(prompt, error)``：

    * 提示词不存在 → ``(None, "Agent提示词未找到")``；
    * 成功 → ``(prompt, None)``。
    """
    prompt = load_prompt(agent_id, prompts_dir)
    if not prompt:
        return None, "Agent提示词未找到"
    if agent_id == "task_publisher":
        template_path = os.path.join(prompts_dir, TASK_PUBLISHER_TEMPLATE)
        template = _read_text_file(template_path)
        if template is not None:
            prompt += "\n\n" + template
        prompt += (
            "\n\n请严格输出JSON格式，放在```json代码块中。"
            "不要输出任何其他文字。"
        )
    return prompt, None


def process_agent_action(
    agent_id: Any,
    file_paths: Any,
    user_text: Any,
    notes_dir: str,
    prompts_dir: str,
    api_config: Optional[Dict[str, Any]] = None,
    raw_dir: Optional[str] = None,
    classified_dir: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[str], Optional[int]]:
    """执行一次 Agent 处理（服务端直调 LLM）。

    返回 ``(payload, error, status_code)``：

    * 成功 → ``({"agent", "output", "files_processed"}, None, None)``；
    * 参数 / 提示词 / 文件问题 → ``(None, error, status)``；
    * LLM 调用失败 → ``(None, str(e), 500)``。
    """
    from server.ai import llm_client

    files = list(file_paths) if isinstance(file_paths, list) else []
    text = user_text if isinstance(user_text, str) else ""

    task_context = None
    if agent_id == "task_publisher":
        task_context = build_task_context_action()

    message, error, status = build_process_user_message(
        agent_id, files, text, notes_dir, raw_dir, classified_dir, task_context
    )
    if error is not None:
        return None, error, status

    prompt, error = build_process_prompt(agent_id, prompts_dir)
    if error is not None:
        return None, error, 404

    try:
        output = llm_client.call_llm(prompt, message, api_config)
    except Exception as exc:  # noqa: BLE001 - 上游错误原样回传（与 legacy 一致）
        return None, str(exc), 500

    return {
        "agent": agent_id,
        "output": output,
        "files_processed": files,
    }, None, None
