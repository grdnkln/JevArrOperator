"""TypeSafe Jev client with token-limit splitting and decision logging."""

from __future__ import annotations

from typing import Any

from app.events import JobLog


class Answers:
    def __init__(self):
        self.choices = {}
        self.nouls = {}


class JevClient:
    def __init__(self, api_key: str, log: JobLog | None = None, model: str = "jev-latest"):
        self.api_key = api_key
        self.log = log
        self.model = model

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def bind(self, log: JobLog) -> "JevClient":
        return JevClient(self.api_key, log=log, model=self.model)

    def ask(self, state: Any, questions: dict) -> Any:
        if not self.configured:
            raise RuntimeError("JEV_API_KEY is not set")
        from typesafe_sdk import TypeSafeAPIError, TypeSafeClient

        try:
            with TypeSafeClient(api_key=self.api_key, model=self.model) as client:
                result = client.system_one(state=state, questions=questions)
        except TypeSafeAPIError:
            raise
        if self.log:
            summary = {}
            for key, answer in (result.choices or {}).items():
                summary[key] = {"choice": answer.choice}
            for key, answer in (result.nouls or {}).items():
                summary[key] = {"noul": answer.noul}
            self.log.jev("Jev answered", {"questions": list(questions), "answers": summary})
        return result

    def collect(self, state: Any, questions: dict, into: Answers) -> None:
        from typesafe_sdk import TypeSafeAPIError

        try:
            result = self.ask(state, questions)
        except TypeSafeAPIError as error:
            if "max_tokens_exceeded" not in str(error) or len(questions) < 2:
                raise
            keys = list(questions)
            mid = len(keys) // 2
            self.collect(state, {k: questions[k] for k in keys[:mid]}, into)
            self.collect(state, {k: questions[k] for k in keys[mid:]}, into)
            return
        into.choices.update(result.choices)
        into.nouls.update(result.nouls)
