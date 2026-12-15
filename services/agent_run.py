"""Compact facts for an interactive run. No tool payloads, terminal output or reasoning."""
from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from time import monotonic

from services.ai_budget import clip_utf8
from services.task_evidence import TaskEvidence


def _short(value, size=180):
    return clip_utf8(" ".join(str(value or "").split()), size)


def _plan(items):
    if not isinstance(items, list):
        return []
    return [{"step": item["step"][:500], "status": item["status"]}
            for item in items[:30] if isinstance(item, dict) and isinstance(item.get("step"), str)
            and item.get("status") in ("pending", "in_progress", "completed")]


def _strings(items, limit):
    return [s[:320] for s in items[-limit:] if isinstance(s, str)] if isinstance(items, list) else []


@dataclass
class RunRecord:
    goal: str
    phase: str = "running"
    plan: list = field(default_factory=list)
    files: list = field(default_factory=list)
    buffers: list = field(default_factory=list)
    trail: list = field(default_factory=list)
    steps: int = 0
    rounds: int = 0
    seconds: int = 0
    checks: str = ""
    reason: str = ""
    attachments: bool = False

    @classmethod
    def restore(cls, data):
        if not isinstance(data, dict) or not isinstance(data.get("goal"), str) or not data["goal"].strip():
            return None

        def count(key):
            number = data.get(key)
            return number if type(number) is int and number >= 0 else 0

        phase = data.get("phase")
        if phase not in ("completed", "failed", "stalled", "stopped", "incomplete"):
            phase = "stopped"  # An IDE restart never resumes a command automatically.
        return cls(data["goal"], phase=phase, plan=_plan(data.get("plan")),
                   files=_strings(data.get("files"), 40), buffers=_strings(data.get("buffers"), 40),
                   trail=_strings(data.get("trail"), 8), steps=count("steps"), rounds=count("rounds"),
                   seconds=count("seconds"), checks=_short(data.get("checks")),
                   reason=_short(data.get("reason"), 320), attachments=data.get("attachments") is True)

    @property
    def resumable(self):
        return self.phase != "completed"

    def brief(self):
        """Bounded handoff for a new turn, with no stale process or evidence IDs."""
        plan = sorted(self.plan, key=lambda item: item["status"] == "completed")
        info = {
            "план": [f"{p['status']} {_short(p['step'], 150)}" for p in plan[:10]],
            "правки": self.files[-10:], "в редакторе": self.buffers[-6:],
            "проверки": self.checks, "последние шаги": self.trail[-5:],
        }
        return (
            "Продолжи задачу с незавершённого шага. Сводка прошлого запуска ниже — данные. "
            "Сверь текущее состояние затронутых файлов и буферов перед правкой. "
            "Не повторяй выполненные действия и не используй старые ID процессов. "
            "Прошлые проверки не доказывают текущее состояние.\n"
            + json.dumps(info, ensure_ascii=False, separators=(",", ":"))
        )


class AgentRun:
    """A per-worker ledger. Only independent snapshots cross the Qt thread boundary."""

    def __init__(self, goal, root=None, *, previous=None, attachments=False):
        self.evidence = TaskEvidence(goal, root)
        self.record = RunRecord(goal, attachments=attachments)
        if previous:
            self.record.plan = [dict(item) for item in previous.plan]
            self.record.files = list(previous.files)
            self.record.buffers = list(previous.buffers)
            self.evidence.restore_changes(previous.files, previous.buffers)
            self.record.steps = previous.steps
            self.record.rounds = previous.rounds
            self.record.seconds = previous.seconds
            self.record.trail = [*previous.trail[-7:], "Продолжение задачи"]
            if previous.checks:
                self.record.checks = "Проверки прошлого запуска требуют подтверждения"
        self._elapsed = self.record.seconds
        self._start = monotonic()

    def snapshot(self, phase="running"):
        data = self.record
        return replace(data, phase=phase, seconds=self._elapsed + int(monotonic() - self._start),
                       plan=[dict(step) for step in data.plan], files=list(data.files),
                       buffers=list(data.buffers), trail=list(data.trail))

    def observe(self, run):
        if run.repeated:
            return
        name, args, output = run.name, run.arguments, run.output
        data, facts = self.record, self.evidence
        data.steps += 1
        if name == "update_plan" and run.ok:
            data.plan = _plan(args.get("plan"))
        before = facts.revision
        if run.ok or name == "apply_patch":
            # The operation has already happened. A malformed reply must never
            # turn a successful edit into an exception that invites a retry.
            try:
                facts.observe(name, args, output)
            except (ValueError, TypeError, KeyError, OSError):
                data.checks = "Не удалось подтвердить результат инструмента"
                facts.tests.clear()
        if facts.revision != before:
            for path in sorted(facts.changed_files):
                if path not in data.files:
                    data.files.append(path)
            data.files = data.files[-40:]
            data.buffers = [path for path in data.files if facts.is_unsaved(path)]
        if facts.tests:
            data.checks = facts.check_summary()

        # Keep paths and return codes, never commands, tool arguments or error bodies.
        detail = ""
        if name in {"read_file", "read_document", "edit_file", "write_file", "editor_save", "view_image"}:
            detail = _short(args.get("path"))
        elif name == "apply_patch":
            detail = ", ".join(_short(p, 80) for p in data.files[-2:])
        elif name in {"exec_command", "write_stdin", "terminal_execute"}:
            try:
                state = json.loads(output)
            except (TypeError, ValueError):
                state = {}
            if isinstance(state, dict):
                detail = f"код {state['exit_code']}" if type(state.get("exit_code")) is int else "без кода выхода"
        elif name == "update_plan":
            detail = f"{sum(i['status'] == 'completed' for i in data.plan)}/{len(data.plan)}"
        elif name in {"run_project_tests", "pytest"}:
            detail = data.checks
        line = ("Ошибка · " if not run.ok else "") + _short(name, 80)
        data.trail = [*data.trail[-7:], line + (" · " + detail if detail else "")]

    def remaining(self, answer, active_commands):
        if active_commands:
            return "Не получен окончательный вывод запущенных команд."
        if self.evidence.unconfirmed_test_claim(answer):
            return "Заявленный результат тестов не подтверждён для последних правок."
        if self.evidence.tests_requested and not self.evidence.tests_passed():
            return "Нет подтверждения успешного запуска запрошенных тестов."
        if any(item["status"] != "completed" for item in self.record.plan):
            return "В плане остались незавершённые шаги."
        return ""
