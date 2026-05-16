from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Any

import requests

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None


from config_loader import AppConfig


class NotionApiError(Exception):
    pass


class NotionConfigError(Exception):
    pass


class NotionClient:
    """
    The only module allowed to make Notion API calls.

    Hard boundary:
    - No clipboard access.
    - No queue directory knowledge.
    - No file upload logic.
    """

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.logger = logging.getLogger(__name__)

        self.base_url = str(
            self.config.get("notion.base_url", "https://api.notion.com/v1")
        ).rstrip("/")

        self.api_version = str(
            self.config.get("notion.api_version", "2026-03-11")
        )

        self.timeout_seconds = float(
            self.config.get("notion.request_timeout_seconds", 30)
        )

        self.max_retries = int(self.config.get("notion.max_retries", 3))
        self.token = self._load_token()

    def _load_token(self) -> str:
        token_env = str(self.config.get("notion.token_env", "NOTION_TOKEN"))

        token = os.getenv(token_env)

        if token and token.strip():
            return token.strip()

        loaded_paths = self._load_local_env_files(token_env)

        token = os.getenv(token_env)

        if token and token.strip():
            self.logger.info(
                "Loaded Notion token from local env file. token_env=%s",
                token_env,
            )
            return token.strip()

        searched = ", ".join(str(path) for path in loaded_paths)

        raise NotionConfigError(
            f"Missing Notion token. Set environment variable: {token_env}. "
            f"Also checked local env files: {searched}"
        )


    def _load_local_env_files(self, token_env: str) -> list[Path]:
        checked_paths: list[Path] = []

        for env_path in self._candidate_env_paths():
            checked_paths.append(env_path)

            if not env_path.exists():
                continue

            if load_dotenv is not None:
                load_dotenv(dotenv_path=env_path, override=False)
            else:
                self._manual_load_env_file(env_path)

            token = os.getenv(token_env)

            if token and token.strip():
                break

        return checked_paths


    def _candidate_env_paths(self) -> list[Path]:
        paths: list[Path] = []

        project_root = Path(__file__).resolve().parents[1]

        paths.extend(
            [
                project_root / "token.env",
                project_root / ".env",
                Path.cwd() / "token.env",
                Path.cwd() / ".env",
            ]
        )

        config_path = getattr(self.config, "path", None)

        if config_path is not None:
            config_path = Path(config_path)
            paths.extend(
                [
                    config_path.parent / "token.env",
                    config_path.parent / ".env",
                    config_path.parent.parent / "token.env",
                    config_path.parent.parent / ".env",
                ]
            )

        unique_paths: list[Path] = []
        seen: set[str] = set()

        for path in paths:
            key = str(path)

            if key in seen:
                continue

            seen.add(key)
            unique_paths.append(path)

        return unique_paths


    def _manual_load_env_file(self, env_path: Path) -> None:
        try:
            lines = env_path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return

        for line in lines:
            stripped = line.strip()

            if not stripped or stripped.startswith("#"):
                continue

            if "=" not in stripped:
                continue

            key, value = stripped.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")

            if key and key not in os.environ:
                os.environ[key] = value

    def resolve_data_source_id(self) -> str:
        data_source_id = (
            self.config.get("target.notion_data_source_id")
            or self.config.get("target.data_source_id")
        )

        if data_source_id and str(data_source_id).strip():
            return str(data_source_id).strip()

        database_id = self.config.get("target.notion_database_id")

        if not database_id or not str(database_id).strip():
            raise NotionConfigError(
                "Missing target.notion_data_source_id. "
                "Fallback target.notion_database_id is also missing."
            )

        database = self.retrieve_database(str(database_id).strip())
        data_sources = database.get("data_sources")

        if not isinstance(data_sources, list) or not data_sources:
            raise NotionConfigError(
                "Database response did not include data_sources. "
                "Set target.notion_data_source_id explicitly."
            )

        if len(data_sources) > 1:
            ids = [item.get("id") for item in data_sources if isinstance(item, dict)]
            raise NotionConfigError(
                "Database contains multiple data sources. "
                f"Set target.notion_data_source_id explicitly. Found: {ids}"
            )

        first = data_sources[0]

        if not isinstance(first, dict) or not first.get("id"):
            raise NotionConfigError(
                "Could not infer data source id from database response."
            )

        inferred_id = str(first["id"])
        self.logger.info("Inferred data_source_id from database: %s", inferred_id)
        return inferred_id

    def retrieve_database(self, database_id: str) -> dict[str, Any]:
        return self._request("GET", f"/databases/{database_id}")

    def retrieve_data_source(self, data_source_id: str) -> dict[str, Any]:
        return self._request("GET", f"/data_sources/{data_source_id}")

    def query_data_source(
        self,
        data_source_id: str,
        filter_obj: dict[str, Any] | None = None,
        page_size: int = 10,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "page_size": page_size,
        }

        if filter_obj is not None:
            body["filter"] = filter_obj

        return self._request(
            "POST",
            f"/data_sources/{data_source_id}/query",
            json_body=body,
        )

    def find_pages_by_property_equals(
        self,
        data_source_id: str,
        property_name: str,
        property_type: str,
        value: str,
        page_size: int = 3,
    ) -> list[dict[str, Any]]:
        if property_type not in {"title", "rich_text"}:
            raise NotionApiError(
                "Primary key lookup currently supports only title or rich_text "
                f"properties. Got: {property_type}"
            )

        filter_obj = {
            "property": property_name,
            property_type: {
                "equals": value,
            },
        }

        response = self.query_data_source(
            data_source_id=data_source_id,
            filter_obj=filter_obj,
            page_size=page_size,
        )

        results = response.get("results", [])

        if not isinstance(results, list):
            raise NotionApiError("Unexpected query response: results is not a list.")

        return results

    def create_page(
        self,
        data_source_id: str,
        properties: dict[str, Any],
    ) -> dict[str, Any]:
        body = {
            "parent": {
                "data_source_id": data_source_id,
            },
            "properties": properties,
        }

        return self._request("POST", "/pages", json_body=body)

    def update_page(
        self,
        page_id: str,
        properties: dict[str, Any],
    ) -> dict[str, Any]:
        body = {
            "properties": properties,
        }

        return self._request("PATCH", f"/pages/{page_id}", json_body=body)

    def _request(
        self,
        method: str,
        path: str,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}"

        headers = {
            "Authorization": f"Bearer {self.token}",
            "Notion-Version": self.api_version,
            "Content-Type": "application/json",
        }

        last_error: Exception | None = None

        for attempt in range(1, self.max_retries + 1):
            try:
                response = requests.request(
                    method=method,
                    url=url,
                    headers=headers,
                    json=json_body,
                    timeout=self.timeout_seconds,
                )

                if response.status_code == 429 and attempt < self.max_retries:
                    retry_after = response.headers.get("Retry-After")
                    sleep_seconds = float(retry_after) if retry_after else 1.0
                    self.logger.warning(
                        "Notion rate limited request. Sleeping %s seconds.",
                        sleep_seconds,
                    )
                    time.sleep(sleep_seconds)
                    continue

                if response.status_code >= 400:
                    raise NotionApiError(
                        f"Notion API error {response.status_code} "
                        f"for {method} {path}: {response.text}"
                    )

                data = response.json()

                if not isinstance(data, dict):
                    raise NotionApiError(
                        f"Unexpected Notion API response shape for {method} {path}."
                    )

                return data

            except requests.RequestException as exc:
                last_error = exc

                if attempt < self.max_retries:
                    sleep_seconds = min(2 ** (attempt - 1), 8)
                    self.logger.warning(
                        "Notion request failed. Retrying in %s seconds. Error=%s",
                        sleep_seconds,
                        exc,
                    )
                    time.sleep(sleep_seconds)
                    continue

        raise NotionApiError(
            f"Notion request failed after {self.max_retries} attempt(s): "
            f"{method} {path}; error={last_error}"
        )